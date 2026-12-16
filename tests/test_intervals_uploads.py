"""Activities intervals.icu is missing, uploaded once each (#559 step 3): opt-in, the original
file, nothing for what intervals.icu has (read or on its own list), Undo deletes the upload.
Fakes only."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from fitgen import activity_fit
from sqlalchemy import select

from vibesynergy.core import timeutil
from vibesynergy.portal import prefs
from vibesynergy.query import intervals_uploads as iu
from vibesynergy.sources.intervals_icu import client as icu_client
from vibesynergy.store.schema import activity, audit_log, garmin_upload_ledger, sync_upload_ledger

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
SINCE = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
START = datetime(2026, 12, 9, 19, 30, tzinfo=UTC)
FIT = activity_fit(START, 60)
_ON = {iu.common.PREF: {"intervals": {"on": True, "since": SINCE.isoformat()}}}


class FakeIcu:
    """intervals.icu's upload, activity list and delete."""

    def __init__(self, existing=None, nameless=False, reply=None) -> None:
        self.listed = list(existing or [])
        self.nameless = nameless
        self.reply = reply
        self.uploads: list[tuple[bytes, str, str]] = []
        self.deleted: list[str] = []

    def activities(self, oldest, newest):
        return list(self.listed)

    def upload_activity(self, data, kind, *, external_id, name=None):
        self.uploads.append((data, kind, external_id))
        if self.reply is not None:
            return dict(self.reply)
        return {"activities": [] if self.nameless else [{"id": "i555"}], "created": True}

    def delete_activity(self, ident):
        self.deleted.append(ident)


def _zip(data: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("1.fit", data)
    return out.getvalue()


def _row(runtime, source, source_id, start, elapsed=3600.0, raw_item_id=None, **values) -> None:
    if raw_item_id is None:
        raw_item_id = runtime.raw.put(
            source=source,
            dataset="activities",
            item_key=source_id,
            payload=b"{}",
            content_type="application/json",
        ).id
    with runtime.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source=source,
                source_id=source_id,
                subject_id=1,
                start_utc=start,
                local_date=start.date(),
                name="Example",
                elapsed_s=elapsed,
                raw_item_id=raw_item_id,
                updated_at=NOW,
                **{"sport": "cycling", "extra": {}, **values},
            )
        )


def _garmin(runtime, ident="9001", start=START, elapsed=3600.0, file=True) -> None:
    if file:
        runtime.raw.put(
            source="garmin",
            dataset="activity_files",
            item_key=ident,
            payload=_zip(FIT),
            content_type="application/zip",
        )
    _row(runtime, "garmin", ident, start, elapsed)


def _ledger(runtime) -> dict[str, dict]:
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(sync_upload_ledger)).mappings().all()
    return {row["activity_key"]: dict(row) for row in rows}


def _audits(runtime):
    with runtime.engine.connect() as conn:
        return conn.execute(select(audit_log).where(audit_log.c.action == iu.ACTION)).all()


def _wire(runtime, monkeypatch, api, ready=True) -> None:
    monkeypatch.setattr(timeutil, "utc_now", lambda: NOW)
    monkeypatch.setattr(iu, "utc_now", lambda: NOW)
    monkeypatch.setattr(iu, "connected", lambda rt: ready)
    monkeypatch.setattr(icu_client.IntervalsIcuClient, "from_env", classmethod(lambda c, **k: api))
    prefs.save(runtime.settings.data_dir, _ON)


def _icu_archive(runtime, items) -> None:
    runtime.raw.put(
        source="intervals_icu",
        dataset="activities",
        item_key="2026-12",
        payload=json.dumps(items).encode(),
        content_type="application/json",
    )


# The client -------------------------------------------------------------------------------


def test_the_client_uploads_a_multipart_file_and_deletes_by_id() -> None:
    seen: list[tuple] = []
    statuses = [201, 200, 200]

    def exchange(method, url, params, headers, body):
        seen.append((method, url, dict(params), dict(headers), body))
        return statuses.pop(0), {}, b'{"activities": [{"id": "i1"}]}' if method == "POST" else b""

    client = icu_client.IntervalsIcuClient(
        "key", "i1", exchange=exchange, interval=0, write_interval=0
    )
    made = client.upload_activity(FIT, "fit", external_id="vs-1", name="Ride")
    assert made["activities"] and made["created"] is True  # 201: intervals.icu made it
    method, url, params, headers, body = seen[0]
    assert (method, url.endswith("/athlete/i1/activities")) == ("POST", True)
    assert params == {"external_id": "vs-1", "name": "Ride"}
    assert headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert FIT in body and b'filename="vs-1.fit"' in body
    client.delete_activity("i9")
    assert seen[1][0] == "DELETE" and seen[1][1].endswith("/activity/i9")
    # 200: the file was there already (de-duped), the id named is not a new activity.
    assert client.upload_activity(FIT, "fit", external_id="vs-1")["created"] is False
    with pytest.raises(icu_client.IntervalsIcuError):
        client.upload_activity(b"x", "exe", external_id="vs-2")


# The job ----------------------------------------------------------------------------------


def test_a_garmin_activity_is_uploaded_once_with_its_original_file(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert iu.run(runtime)["sent"] == 1
    assert [(u[0], u[1]) for u in api.uploads] == [(FIT, "fit")]
    row = _ledger(runtime)["garmin:9001"]
    assert row["state"] == "sent" and row["remote_id"] == "i555"
    assert len(_audits(runtime)) == 1
    assert iu.run(runtime)["sent"] == 0 and len(api.uploads) == 1


def test_only_after_the_switch_and_two_hours_after_the_end(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime, "old", SINCE - timedelta(days=2))
    _garmin(runtime, "recent", NOW - timedelta(minutes=90), elapsed=1800.0)
    assert iu.run(runtime)["sent"] == 0 and api.uploads == [] and _ledger(runtime) == {}


def test_what_intervals_gets_from_garmin_or_strava_is_skipped(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api)
    # Read already: another device recorded it about 6 minutes earlier and 5 % longer.
    _icu_archive(
        runtime,
        [
            {
                "id": "i7",
                "start_date": (START - timedelta(minutes=6)).isoformat(),
                "elapsed_time": 3780,
                "source": "STRAVA",
            }
        ],
    )
    _garmin(runtime)
    _garmin(runtime, "9002", START + timedelta(hours=4))  # a separate one the same day
    result = iu.run(runtime)
    assert result["skipped"] == 1 and result["sent"] == 1
    assert _ledger(runtime)["garmin:9001"]["state"] == "skipped"
    assert len(api.uploads) == 1


def test_intervals_own_list_is_asked_too(runtime, monkeypatch) -> None:
    api = FakeIcu(
        [
            {
                "id": "i9",
                "start_date": (START + timedelta(seconds=30)).isoformat(),
                "elapsed_time": 3600,
            }
        ]
    )
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert iu.run(runtime)["skipped"] == 1 and api.uploads == []
    assert _audits(runtime)[0].outcome == "skipped"


def test_a_strava_only_activity_is_no_file_and_nothing_comes_back(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api)
    _row(runtime, "strava", "1234567", START)
    # The intervals.icu archive itself is never a candidate.
    _icu_archive(
        runtime,
        [{"id": "i1", "start_date": START.isoformat(), "elapsed_time": 3600, "source": "X"}],
    )
    assert iu.run(runtime)["skipped"] == 1  # i1 overlaps the Strava activity: already there
    api2 = FakeIcu()
    _wire(runtime, monkeypatch, api2)
    _row(runtime, "strava", "42", START + timedelta(hours=5))
    assert iu.run(runtime)["no_file"] == 1 and api2.uploads == []
    assert _ledger(runtime)["strava:42"]["state"] == "no_file"


def test_a_garmin_activity_without_a_file_is_no_file(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime, file=False)
    assert iu.run(runtime)["no_file"] == 1
    assert iu.run(runtime)["no_file"] == 0  # not before an hour has passed
    assert api.uploads == []


def test_a_failure_is_in_the_ledger_and_retried_later(runtime, monkeypatch) -> None:
    api = FakeIcu()

    def boom(*a, **k):
        raise icu_client.IntervalsIcuError("intervals.icu HTTP 500: broken")

    api.upload_activity = boom
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert iu.run(runtime)["failed"] == 1
    row = _ledger(runtime)["garmin:9001"]
    assert row["state"] == "failed" and "broken" in row["error"]
    monkeypatch.setattr(iu, "utc_now", lambda: NOW + timedelta(hours=2))
    del api.upload_activity
    assert iu.run(runtime)["sent"] == 1


def test_an_answer_without_an_id_is_kept_and_cannot_be_undone(runtime, monkeypatch) -> None:
    api = FakeIcu(nameless=True)
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert iu.run(runtime)["unverified"] == 1
    assert iu.run(runtime)["unverified"] == 0 and len(api.uploads) == 1
    assert iu.remove(runtime.engine, "garmin:9001", lambda: api) is False
    assert api.deleted == []


def test_a_file_intervals_had_already_is_not_ours_to_delete(runtime, monkeypatch) -> None:
    """intervals.icu de-dupes on the file's hash and then names the athlete's own activity
    (HTTP 200, not 201): it is not recorded as uploaded and Undo never deletes it."""
    api = FakeIcu(reply={"activities": [{"id": "i777"}], "created": False})
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert iu.run(runtime)["skipped"] == 1
    row = _ledger(runtime)["garmin:9001"]
    assert row["state"] == "skipped" and row["remote_id"] is None
    assert iu.run(runtime)["skipped"] == 0 and len(api.uploads) == 1
    assert iu.remove(runtime.engine, "garmin:9001", lambda: api) is False
    assert api.deleted == []


@pytest.mark.parametrize(
    "reply",
    [
        {"activities": [{"id": "i1"}, {"id": "i2"}], "created": True},  # a multisport file
        {"activities": [{"id": "i1"}]},  # a reply that does not say it was new
        {"id": "i1", "created": True},  # another shape
    ],
)
def test_an_unclear_answer_is_never_undoable_and_never_sent_twice(
    runtime, monkeypatch, reply
) -> None:
    api = FakeIcu(reply=reply)
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert iu.run(runtime)["unverified"] == 1
    assert _ledger(runtime)["garmin:9001"]["remote_id"] is None
    assert iu.run(runtime)["unverified"] == 0 and len(api.uploads) == 1
    assert iu.remove(runtime.engine, "garmin:9001", lambda: api) is False
    assert api.deleted == []


def test_copies_we_put_elsewhere_are_not_sent_back(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api)
    _row(runtime, "garmin", "8001", START)
    _row(runtime, "strava", "555001", START + timedelta(hours=5))
    with runtime.engine.begin() as conn:
        conn.execute(
            garmin_upload_ledger.insert().values(
                icu_activity_id="files:1",
                state="sent",
                garmin_activity_id=8001,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        conn.execute(
            sync_upload_ledger.insert().values(
                target="strava",
                activity_key="garmin:1",
                state="sent",
                remote_id="555001",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    assert iu.run(runtime) == {"sent": 0, "unverified": 0, "skipped": 0, "no_file": 0, "failed": 0}
    assert api.uploads == [] and list(_ledger(runtime)) == ["garmin:1"]


def test_other_targets_do_not_send_our_intervals_uploads_on(runtime) -> None:
    items = [
        {"id": "i555", "start_date": START.isoformat(), "elapsed_time": 3600, "source": "OTHER"},
        {"id": "i2", "start_date": (START + timedelta(hours=5)).isoformat(), "elapsed_time": 60},
    ]
    _icu_archive(runtime, items)
    with runtime.engine.begin() as conn:
        conn.execute(
            sync_upload_ledger.insert().values(
                target="intervals",
                activity_key="garmin:1",
                state="sent",
                remote_id="i555",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    found = iu.common.icu_candidates(runtime.engine, runtime.raw, SINCE, NOW, ())
    assert [r["id"] for r in found] == ["i2"]


def test_gates_and_card(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api, ready=False)
    assert iu.due(runtime) is False
    assert iu.run(runtime) == {"skipped": "not_connected"}
    assert iu.card(runtime)["blocked"] == "not_connected" and iu.card(runtime)["ready"] is False
    prefs.save(runtime.settings.data_dir, {iu.common.PREF: {"intervals": {"on": False}}})
    assert iu.run(runtime) == {"skipped": "off"}
    monkeypatch.setattr(iu, "connected", lambda rt: True)
    assert iu.card(runtime)["ready"] is True


def test_undo_deletes_exactly_that_activity_and_it_stays_undone(runtime, monkeypatch) -> None:
    api = FakeIcu()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    iu.run(runtime)
    assert iu.remove(runtime.engine, "garmin:9001", lambda: api) is True
    assert api.deleted == ["i555"]
    assert _ledger(runtime)["garmin:9001"]["state"] == "removed"
    assert iu.remove(runtime.engine, "unknown", lambda: api) is False
    assert iu.run(runtime)["sent"] == 0 and len(api.uploads) == 1
    assert any(a.detail.get("removed") for a in _audits(runtime))


def test_the_switch_never_backfills(runtime) -> None:
    iu.set_enabled(runtime.settings.data_dir, True, NOW)
    assert iu.since_of(runtime.settings.data_dir) == NOW
    assert iu.enabled(runtime.settings.data_dir)
