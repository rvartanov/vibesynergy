"""The read-only count of Garmin data that changed while the watch did not sync (#125).
All data is made up."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vibesynergy.core.config import Settings
from vibesynergy.store.blobs import BlobStore
from vibesynergy.store.db import create_db_engine
from vibesynergy.store.raw import RawStore, encode_payload
from vibesynergy.store.schema import metadata

spec = importlib.util.spec_from_file_location(
    "garmin_sync_probe", Path(__file__).parents[1] / "tools" / "garmin_sync_probe.py"
)
assert spec and spec.loader
probe = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = probe  # its dataclasses look their module up
spec.loader.exec_module(probe)

START = datetime.now(UTC).replace(microsecond=0) - timedelta(days=2)


@pytest.fixture
def archive(tmp_path):
    settings = Settings(config_path=tmp_path / "config.toml", data_dir=tmp_path)
    engine = create_db_engine(settings.db_path)
    metadata.create_all(engine)
    raw = RawStore(engine, BlobStore(settings.blob_dir))

    def fetch(minute: int, device: int | None, **datasets) -> None:
        """One sync round: the device time first, then the data a second later."""
        now = START + timedelta(minutes=minute)
        time = {"error": "no answer"}
        if device is not None:
            moment = START + timedelta(minutes=device)
            time = {"last_device_sync": moment.replace(tzinfo=None).isoformat() + ".0"}
        given = [("sync_timestamp", time, now)]
        given += [(name, value, now + timedelta(seconds=1)) for name, value in datasets.items()]
        for name, value, at in given:
            payload, kind = encode_payload(value)
            raw.put(
                source="garmin",
                dataset=name,
                item_key="one",
                payload=payload,
                content_type=kind,
                fetched_at=at,
            )

    yield fetch, engine, raw.blobs, tmp_path
    engine.dispose()


def _row(archive, dataset="daily"):
    _, engine, blobs, _ = archive
    return probe.measure(engine, blobs, START - timedelta(days=1))[dataset]


def test_a_change_after_a_sync_of_the_watch_counts_as_with_sync(archive) -> None:
    fetch = archive[0]
    fetch(0, -5, daily={"steps": 1})
    fetch(10, 8, daily={"steps": 2})
    fetch(20, 8, daily={"steps": 2})
    row = _row(archive)
    assert (row.with_sync, row.no_sync, row.unclear) == (1, 0, 0)


def test_a_change_without_a_sync_counts_with_its_fields(archive) -> None:
    fetch = archive[0]
    fetch(0, -5, daily={"steps": 1, "note": "a", "2026-01-02": 1})
    fetch(10, -5, daily={"steps": 1, "note": "b", "2026-01-02": 2})
    fetch(90, -5, daily={"steps": 1, "note": "c", "2026-01-02": 2})
    fetch(100, -5)
    row = _row(archive)
    assert (row.with_sync, row.no_sync, row.late, row.unclear) == (0, 2, 1, 0)
    assert row.fields == {"note": 2, "(other)": 1}


def test_a_sync_during_the_fetch_is_not_called_no_sync(archive) -> None:
    fetch = archive[0]
    fetch(0, -5, daily={"steps": 1})
    fetch(10, -5, daily={"steps": 2})  # the watch may have synced after the time was asked
    assert _row(archive).unclear == 1
    fetch(20, 10, daily={"steps": 2})  # and it did
    row = _row(archive)
    assert (row.no_sync, row.unclear) == (0, 1)


def test_a_failed_or_missing_measurement_is_unclear(archive) -> None:
    fetch = archive[0]
    fetch(0, -5, daily={"steps": 1})
    fetch(10, None, daily={"steps": 2})
    fetch(20, -5, daily={"steps": 3})
    fetch(30, -5)
    row = _row(archive)
    assert (row.with_sync, row.no_sync, row.unclear) == (0, 0, 2)


def test_a_new_item_long_after_the_last_sync_is_counted_apart(archive) -> None:
    fetch = archive[0]
    fetch(0, -5, daily={"steps": 1})
    fetch(120, -5, weight={"kg": 1})
    fetch(130, -5)
    assert _row(archive).new_late == 0
    assert _row(archive, "weight").new_late == 1


def test_the_report_shows_no_personal_data_and_writes_nothing(archive, capsys) -> None:
    fetch, engine, _, folder = archive
    fetch(0, -5, daily={"steps": 12345, "note": "private words"})
    fetch(10, -5, daily={"steps": 54321, "note": "private words"})
    fetch(20, -5)
    engine.dispose()

    def state() -> dict[str, str]:
        files = [
            p
            for p in folder.rglob("*")
            if p.is_file() and p.suffix not in (".sqlite-shm", ".sqlite-wal")
        ]
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}

    before = state()
    probe.main(["--data", str(folder), "--days", "5"])
    out = capsys.readouterr().out
    assert state() == before
    assert "daily" in out and "steps 1" in out
    for private in ("12345", "54321", "private", str(START.date()), json.dumps("one")):
        assert private not in out


def test_without_measurements_it_says_so(archive, capsys) -> None:
    folder = archive[3]
    probe.main(["--data", str(folder)])
    assert "No device sync times" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        probe.main(["--data", str(folder / "nowhere")])
