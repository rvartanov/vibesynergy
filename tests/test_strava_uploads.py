"""Activities Strava is missing, uploaded once each (#559 step 2): opt-in, the original file,
never a Strava activity back to Strava, nothing for what Strava already has. Fakes only."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from fitgen import activity_fit
from sqlalchemy import select

from vibesynergy.core import timeutil
from vibesynergy.portal import prefs
from vibesynergy.query import garmin_rides
from vibesynergy.query import strava_uploads as su
from vibesynergy.sources import oauth
from vibesynergy.sources.strava import client as strava_client
from vibesynergy.store.schema import activity, audit_log, garmin_upload_ledger, sync_upload_ledger

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
HOST = "http://localhost"
WRITE = {"x-vibesynergy": "portal", "origin": HOST}
SINCE = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
START = datetime(2026, 12, 9, 19, 30, tzinfo=UTC)
FIT = activity_fit(START, 60)
_ON = {su.common.PREF: {"strava": {"on": True, "since": SINCE.isoformat()}}}


class FakeStrava:
    """Strava as the uploads API shows it; it cannot delete an activity."""

    def __init__(self, existing=None, error: str | None = None, slow: bool = False) -> None:
        self.activities = list(existing or [])
        self.error = error
        self.slow = slow
        self.uploads: list[tuple[bytes, str, str]] = []
        self.polls = 0

    def upload_activity(self, data, kind, *, external_id, name=None):
        self.uploads.append((data, kind, external_id))
        if not self.error and not self.slow:
            self.activities.append(
                {"id": 555001, "start_date": START.isoformat(), "elapsed_time": 3600}
            )
        return {"id": 77, "id_str": "77", "status": "processing", "activity_id": None}

    def upload_status(self, upload_id):
        self.polls += 1
        if self.error:
            return {"id": 77, "error": self.error, "activity_id": None}
        if self.slow:
            return {"id": 77, "status": "processing", "activity_id": None}
        return {"id": 77, "activity_id": 555001, "error": None}

    def get(self, path, **params):
        assert path == "/athlete/activities"
        return list(self.activities)


class FakeIcu:
    def __init__(self, files=None) -> None:
        self.files = files or {}
        self.asked: list[str] = []

    def activity_file(self, ident):
        self.asked.append(ident)
        return self.files.get(ident)


def _zip(data: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("1.fit", data)
    return out.getvalue()


def _garmin(runtime, ident="9001", start=START, elapsed=3600.0, file=True, **values) -> None:
    stored = runtime.raw.put(
        source="garmin",
        dataset="activities",
        item_key=ident,
        payload=b"{}",
        content_type="application/json",
    )
    if file:
        runtime.raw.put(
            source="garmin",
            dataset="activity_files",
            item_key=ident,
            payload=_zip(FIT),
            content_type="application/zip",
        )
    _row(runtime, "garmin", ident, start, elapsed, stored.id, **values)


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


def _ledger(runtime) -> dict[str, dict]:
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(sync_upload_ledger)).mappings().all()
    return {row["activity_key"]: dict(row) for row in rows}


def _wire(runtime, monkeypatch, api, icu=None, ready=True) -> None:
    monkeypatch.setattr(timeutil, "utc_now", lambda: NOW)
    monkeypatch.setattr(su, "utc_now", lambda: NOW)
    monkeypatch.setattr(su, "connected", lambda rt: ready)
    monkeypatch.setattr(su, "may_write", lambda secrets_dir: ready)
    monkeypatch.setattr(su, "_icu_ready", lambda rt: icu is not None)
    from vibesynergy.sources.intervals_icu import client as icu_client

    monkeypatch.setattr(icu_client.IntervalsIcuClient, "from_env", classmethod(lambda c, **k: icu))
    monkeypatch.setattr(strava_client, "StravaClient", lambda *a, **k: api)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    prefs.save(runtime.settings.data_dir, _ON)


def _audits(runtime):
    with runtime.engine.connect() as conn:
        return conn.execute(select(audit_log).where(audit_log.c.action == su.ACTION)).all()


# The client -------------------------------------------------------------------------------


def test_the_client_uploads_a_file_with_the_write_scope_and_cannot_delete(tmp_path) -> None:
    from vibesynergy.core.secrets import SecretStore

    store = SecretStore(tmp_path, "strava")
    store.set(
        oauth.TOKENS,
        {
            "access_token": "t",
            "refresh_token": "r",
            "expires_at": 4_000_000_000,
            "scope": "read,activity:write",
        },
    )
    seen: list[tuple] = []

    def http(method, url, params, headers):
        seen.append((method, url, params, headers))
        return strava_client.Response(201, {}, {"id": 5, "activity_id": None})

    client = strava_client.StravaClient(store, http=http)
    assert client.upload_activity(FIT, "fit", external_id="vs-1", name="Ride")["id"] == 5
    method, url, params, headers = seen[0]
    assert (method, url) == ("POST", f"{strava_client.API}/uploads")
    assert params["file"] == ("vs-1.fit", FIT) and params["data_type"] == "fit"
    assert headers["Authorization"] == "Bearer t"
    with pytest.raises(ValueError):
        client.upload_activity(b"x", "exe", external_id="vs-2")
    assert not hasattr(client, "delete_activity")


# The job ----------------------------------------------------------------------------------


def test_a_garmin_activity_is_uploaded_once_with_its_original_file(runtime, monkeypatch) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert su.run(runtime)["sent"] == 1
    assert [(u[0], u[1]) for u in api.uploads] == [(FIT, "fit")]
    row = _ledger(runtime)["garmin:9001"]
    assert row["state"] == "sent" and row["remote_id"] == "555001" and row["upload_id"] == "77"
    audits = _audits(runtime)
    assert len(audits) == 1 and audits[0].outcome == "ok"
    assert su.run(runtime)["sent"] == 0 and len(api.uploads) == 1


def test_only_activities_after_the_switch_and_two_hours_after_the_end(runtime, monkeypatch) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime, "old", SINCE - timedelta(days=2))
    recent = NOW - timedelta(minutes=90)
    _garmin(runtime, "recent", recent, elapsed=1800.0)
    assert su.run(runtime)["sent"] == 0 and api.uploads == []
    assert _ledger(runtime) == {}


def test_nothing_goes_back_to_strava(runtime, monkeypatch) -> None:
    api = FakeStrava()
    icu = FakeIcu({"i1": FIT, "i2": FIT})
    _wire(runtime, monkeypatch, api, icu)
    _row(runtime, "strava", "1234567", START)
    _row(runtime, "strava_export", "77", START + timedelta(hours=5))
    items = [
        {"id": "i1", "start_date": "2026-12-09T08:00:00Z", "elapsed_time": 600, "source": "STRAVA"},
    ]
    import json

    runtime.raw.put(
        source="intervals_icu",
        dataset="activities",
        item_key="2026-12",
        payload=json.dumps(items).encode(),
        content_type="application/json",
    )
    assert su.run(runtime)["sent"] == 0
    assert api.uploads == [] and icu.asked == [] and _ledger(runtime) == {}


def test_an_activity_strava_already_has_from_another_device_is_skipped(
    runtime, monkeypatch
) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    # A bike computer recorded the same session about 6 minutes earlier and 5 % longer.
    _row(runtime, "strava", "42", START - timedelta(minutes=6), elapsed=3780.0)
    _garmin(runtime)
    # A separate activity the same day is sent.
    _garmin(runtime, "9002", START + timedelta(hours=4))
    result = su.run(runtime)
    assert result["skipped"] == 1 and result["sent"] == 1
    assert _ledger(runtime)["garmin:9001"]["state"] == "skipped"
    assert len(api.uploads) == 1


def test_garmins_own_link_to_strava_is_caught_on_strava_itself(runtime, monkeypatch) -> None:
    # VibeSynergy has not read the copy yet, Strava has it.
    api = FakeStrava(
        [{"id": 9, "start_date": (START + timedelta(seconds=30)).isoformat(), "elapsed_time": 3600}]
    )
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert su.run(runtime)["skipped"] == 1 and api.uploads == []
    assert _audits(runtime)[0].outcome == "skipped"


def test_strava_refusing_a_duplicate_counts_as_the_same(runtime, monkeypatch) -> None:
    api = FakeStrava(error="vs.fit duplicate of activity 123")
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert su.run(runtime)["skipped"] == 1
    assert _ledger(runtime)["garmin:9001"]["state"] == "skipped"


def test_a_garmin_activity_without_a_file_is_no_file_and_the_other_copy_is_used(
    runtime, monkeypatch
) -> None:
    import json

    api = FakeStrava()
    icu = FakeIcu({"i1": FIT})
    _wire(runtime, monkeypatch, api, icu)
    _garmin(runtime, file=False)
    items = [
        {"id": "i1", "start_date": START.isoformat(), "elapsed_time": 3600, "source": "GARMIN"}
    ]
    runtime.raw.put(
        source="intervals_icu",
        dataset="activities",
        item_key="2026-12",
        payload=json.dumps(items).encode(),
        content_type="application/json",
    )
    assert su.run(runtime)["sent"] == 1
    assert list(_ledger(runtime)) == ["i1"] and icu.asked == ["i1"]


def test_without_any_file_it_is_no_file_and_tried_again(runtime, monkeypatch) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime, file=False)
    assert su.run(runtime)["no_file"] == 1
    assert su.run(runtime)["no_file"] == 0  # not before an hour has passed
    assert _ledger(runtime)["garmin:9001"]["state"] == "no_file" and api.uploads == []


def test_a_failure_is_in_the_ledger_and_retried_later(runtime, monkeypatch) -> None:
    api = FakeStrava(error="the file is corrupt")
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert su.run(runtime)["failed"] == 1
    row = _ledger(runtime)["garmin:9001"]
    assert row["state"] == "failed" and "corrupt" in row["error"]
    api.error = None
    assert su.run(runtime)["failed"] == 0 and len(api.uploads) == 1  # an hour has not passed
    monkeypatch.setattr(su, "utc_now", lambda: NOW + timedelta(hours=2))
    assert su.run(runtime)["sent"] == 1


def test_an_upload_still_processing_is_kept_and_never_sent_twice(runtime, monkeypatch) -> None:
    api = FakeStrava(slow=True)
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert su.run(runtime)["unverified"] == 1
    assert _ledger(runtime)["garmin:9001"]["state"] == "unverified"
    monkeypatch.setattr(su, "utc_now", lambda: NOW + timedelta(days=1))
    su.run(runtime)
    assert len(api.uploads) == 1


def test_a_copy_put_on_garmin_by_us_is_not_sent_back(runtime, monkeypatch) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime, "8001")
    with runtime.engine.begin() as conn:
        conn.execute(
            garmin_upload_ledger.insert().values(
                icu_activity_id="strava:1",
                state="sent",
                garmin_activity_id=8001,
                created_at=NOW,
                updated_at=NOW,
            )
        )
    assert su.run(runtime)["sent"] == 0 and api.uploads == []


def test_the_garmin_target_does_not_send_our_strava_uploads_back(runtime) -> None:
    _row(runtime, "strava", "555001", START)
    _row(runtime, "strava", "999", START + timedelta(hours=5))
    with runtime.engine.begin() as conn:
        conn.execute(
            sync_upload_ledger.insert().values(
                target="strava",
                activity_key="garmin:9001",
                state="sent",
                remote_id="555001",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    found = garmin_rides.candidates(runtime.engine, runtime.raw, SINCE, NOW, icu=False)
    assert [r["id"] for r in found] == ["strava:999"]


def test_gates(runtime, monkeypatch) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api, ready=False)
    assert su.due(runtime) is False
    assert su.run(runtime) == {"skipped": "not_connected"}
    monkeypatch.setattr(su, "connected", lambda rt: True)
    assert su.run(runtime) == {"skipped": "no_write_permission"}
    prefs.save(runtime.settings.data_dir, {su.common.PREF: {"strava": {"on": False}}})
    assert su.run(runtime) == {"skipped": "off"}


def test_the_card_says_why_it_is_greyed(runtime, monkeypatch) -> None:
    monkeypatch.setattr(su, "connected", lambda rt: False)
    assert su.card(runtime)["blocked"] == "not_connected" and su.card(runtime)["ready"] is False
    monkeypatch.setattr(su, "connected", lambda rt: True)
    monkeypatch.setattr(su, "may_write", lambda d: False)
    assert su.card(runtime)["blocked"] == "no_write"
    monkeypatch.setattr(su, "may_write", lambda d: True)
    assert su.card(runtime)["blocked"] is None and su.card(runtime)["ready"] is True


def test_write_permission_is_the_activity_write_scope(tmp_path) -> None:
    from vibesynergy.core.secrets import SecretStore

    store = SecretStore(tmp_path, "strava")
    assert su.may_write(tmp_path) is False
    store.set(oauth.TOKENS, {"access_token": "t", "scope": "read,activity:read_all"})
    assert su.may_write(tmp_path) is False
    store.set(oauth.TOKENS, {"access_token": "t", "scope": "read,activity:write"})
    assert su.may_write(tmp_path) is True


# Undo -------------------------------------------------------------------------------------


def test_an_upload_strava_finishes_later_gets_its_activity_without_a_second_upload(
    runtime, monkeypatch
) -> None:
    api = FakeStrava(slow=True)
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    assert su.run(runtime)["unverified"] == 1
    assert su.uploaded_ids(runtime.engine) == set()
    api.slow = False  # Strava is done: the status names the activity
    su.run(runtime)
    row = _ledger(runtime)["garmin:9001"]
    assert row["state"] == "sent" and row["remote_id"] == "555001" and len(api.uploads) == 1
    assert su.uploaded_ids(runtime.engine) == {"555001"}
    assert su.forget(runtime.engine, "garmin:9001") == "555001"  # an undo can name it now


def test_an_upload_strava_refuses_later_is_a_failure_or_a_duplicate(runtime, monkeypatch) -> None:
    api = FakeStrava(slow=True)
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    su.run(runtime)
    api.error = "duplicate of activity 444"
    su.run(runtime)
    assert _ledger(runtime)["garmin:9001"]["state"] == "skipped" and len(api.uploads) == 1


def test_an_undone_upload_is_not_sent_again_from_another_source(runtime, monkeypatch) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    su.run(runtime)
    assert su.forget(runtime.engine, "garmin:9001") == "555001"
    api.activities.clear()  # the athlete deleted it on Strava
    with runtime.engine.begin() as conn:
        conn.execute(activity.delete().where(activity.c.source == "garmin"))
    stored = runtime.raw.put(
        source="files",
        dataset="upload",
        item_key="ride.fit",
        payload=FIT,
        content_type="application/octet-stream",
    )
    _row(runtime, "files", "ride-1", START, raw_item_id=stored.id)  # the same ride, imported
    assert su.run(runtime)["sent"] == 0 and len(api.uploads) == 1
    assert "files:ride-1" not in _ledger(runtime)


def test_undo_only_takes_the_activity_off_the_ledger(runtime, monkeypatch) -> None:
    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    _garmin(runtime)
    su.run(runtime)
    assert su.forget(runtime.engine, "nope") is None
    assert su.forget(runtime.engine, "garmin:9001") == "555001"
    assert _ledger(runtime)["garmin:9001"]["state"] == "removed"
    assert su.forget(runtime.engine, "garmin:9001") is None  # not twice
    assert su.run(runtime)["sent"] == 0 and len(api.uploads) == 1  # never sent again
    assert [a.outcome for a in _audits(runtime)] == ["ok", "ok"]


# The portal -------------------------------------------------------------------------------


def test_the_portal_switch_remove_and_card(runtime, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    api = FakeStrava()
    _wire(runtime, monkeypatch, api)
    prefs.save(runtime.settings.data_dir, {su.common.PREF: None})
    client = TestClient(create_portal_app(runtime), base_url=HOST)
    on = {"changes": {"sync_targets": {"strava": {"on": True, "since": "2020-01-01T00:00:00Z"}}}}
    assert client.post("/api/prefs", json=on, headers=WRITE).status_code == 200
    assert su.enabled(runtime.settings.data_dir)
    assert su.since_of(runtime.settings.data_dir).year != 2020  # the clock is the switch's own
    assert not garmin_rides.enabled(runtime.settings.data_dir)  # the other target is untouched
    prefs.save(runtime.settings.data_dir, _ON)  # an earlier start than the real clock
    _garmin(runtime)
    su.run(runtime)
    assert (
        client.post("/api/strava_uploads/remove", json={"id": "x"}, headers=WRITE).status_code
        == 404
    )
    reply = client.post("/api/strava_uploads/remove", json={"id": "garmin:9001"}, headers=WRITE)
    assert reply.status_code == 200 and reply.json()["data"]["strava_activity_id"] == "555001"
    off = {"changes": {"sync_targets": {"strava": {"on": False}}}}
    assert client.post("/api/prefs", json=off, headers=WRITE).status_code == 200
    assert not su.enabled(runtime.settings.data_dir)
