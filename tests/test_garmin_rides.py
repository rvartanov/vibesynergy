"""Indoor rides from intervals.icu to Garmin: once each, opt-in, nothing for what Garmin has."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fitgen import activity_fit
from sqlalchemy import select

from vibesynergy.core import timeutil
from vibesynergy.portal import prefs
from vibesynergy.query import garmin_rides as gr
from vibesynergy.sources.garmin import client as garmin_client
from vibesynergy.sources.intervals_icu import client as icu_client
from vibesynergy.store.schema import activity, audit_log, garmin_upload_ledger

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
HOST = "http://localhost"
WRITE = {"x-vibesynergy": "portal", "origin": HOST}
SINCE = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
START = datetime(2026, 12, 9, 19, 30, tzinfo=UTC)


def _item(ident: str, start: datetime = START, **extra) -> dict:
    return {
        "id": ident,
        "type": "VirtualRide",
        "source": "OAUTH_CLIENT",
        "oauth_client_name": "MyWhoosh",
        "start_date": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_time": 3600,
        "name": "Example ride",
        **extra,
    }


class FakeIcu:
    def __init__(self, files: dict[str, bytes | None]) -> None:
        self.files = files
        self.asked: list[str] = []

    def activity_file(self, ident: str):
        self.asked.append(ident)
        return self.files.get(ident)


class FakeGarmin:
    def __init__(self, existing: list[dict] | None = None, refuse: bool = False) -> None:
        self.activities = list(existing or [])
        self.refuse = refuse
        self.uploads: list[bytes] = []
        self.deleted: list[int] = []

    def get_activities_by_date(self, first, last):
        return list(self.activities)

    def upload_activity(self, path):
        from pathlib import Path

        if self.refuse:
            raise RuntimeError("409 Conflict")
        self.uploads.append(Path(path).read_bytes())
        self.activities.append(
            {
                "activityId": 7001 + len(self.uploads),
                "startTimeGMT": START.strftime("%Y-%m-%d %H:%M:%S"),
                "duration": 3600.0,
            }
        )
        return {"detailedImportResult": {"successes": [{"internalId": 7001 + len(self.uploads)}]}}

    def delete_activity(self, ident):
        self.deleted.append(ident)

    def create_manual_activity_from_json(self, payload):
        self.manual = [*getattr(self, "manual", []), payload]
        return {"activityId": 9001}


def _ride(ident="r1", **kw) -> dict:
    return {
        "id": ident,
        "start": START,
        "elapsed_s": 3600.0,
        "name": "Example ride",
        "source": "intervals_icu",
        "no_file": False,
        **kw,
    }


FIT = activity_fit(START, 60)
_ON = {gr.PREF: {"garmin": {"on": True, "since": SINCE.isoformat()}}}


def _send(runtime, ride, icu, api) -> str:
    return gr.send_ride(runtime.engine, ride, None, icu, lambda: api, NOW, sleep=lambda _s: None)


def _state(runtime, ident="r1"):
    with runtime.engine.connect() as conn:
        return (
            conn.execute(
                select(garmin_upload_ledger).where(garmin_upload_ledger.c.icu_activity_id == ident)
            )
            .mappings()
            .first()
        )


def test_a_new_ride_is_uploaded_and_read_back(runtime) -> None:
    api = FakeGarmin()
    assert _send(runtime, _ride(), FakeIcu({"r1": FIT}), api) == gr.SENT
    assert api.uploads == [FIT]
    row = _state(runtime)
    assert row["state"] == "sent" and row["garmin_activity_id"] == 7002
    with runtime.engine.connect() as conn:
        audits = conn.execute(select(audit_log).where(audit_log.c.action == gr.ACTION)).all()
    assert len(audits) == 1 and audits[0].outcome == "ok"


def test_a_ride_garmin_already_has_is_skipped(runtime) -> None:
    api = FakeGarmin([{"activityId": 1, "startTimeGMT": "2026-12-09 19:31:00", "duration": 3610.0}])
    icu = FakeIcu({"r1": FIT})
    assert _send(runtime, _ride(), icu, api) == gr.SKIPPED
    assert api.uploads == []
    assert _state(runtime)["state"] == "skipped"


def test_a_ride_already_read_from_garmin_is_skipped_without_a_call(runtime) -> None:
    stored = runtime.raw.put(
        source="garmin",
        dataset="activities",
        item_key="9",
        payload=b"{}",
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source="garmin",
                source_id="9",
                subject_id=1,
                start_utc=START + timedelta(seconds=30),
                local_date=START.date(),
                sport="cycling",
                elapsed_s=3590,
                extra={},
                raw_item_id=stored.id,
                updated_at=NOW,
            )
        )
    icu = FakeIcu({"r1": FIT})
    assert _send(runtime, _ride(), icu, FakeGarmin()) == gr.SKIPPED
    assert icu.asked == []


def test_a_ride_of_another_length_is_not_a_duplicate(runtime) -> None:
    api = FakeGarmin([{"activityId": 1, "startTimeGMT": "2026-12-09 19:30:00", "duration": 1800.0}])
    api.activities.clear()
    assert gr.same_ride(START, 3600, START, 1800) is False
    assert _send(runtime, _ride(), FakeIcu({"r1": FIT}), api) == gr.SENT


def test_garmin_refusing_the_file_as_duplicate_is_a_skip(runtime) -> None:
    api = FakeGarmin(refuse=True)
    assert _send(runtime, _ride(), FakeIcu({"r1": FIT}), api) == gr.SKIPPED


def test_no_file_on_intervals_icu_is_said_not_sent(runtime) -> None:
    assert _send(runtime, _ride(), FakeIcu({}), FakeGarmin()) == gr.NO_FILE
    assert _send(runtime, _ride("r2", no_file=True), FakeIcu({}), FakeGarmin()) == gr.NO_FILE
    assert _state(runtime, "r2")["error"]


def test_a_file_that_is_not_fit_is_an_error(runtime) -> None:
    with pytest.raises(gr.RideError):
        _send(runtime, _ride(), FakeIcu({"r1": b"<html>no</html>" * 4}), FakeGarmin())


def test_a_file_from_another_app_is_sent_as_it_is() -> None:
    assert gr._file_kind(FIT) == "fit"
    assert gr._file_kind(b"<?xml version='1.0'?><gpx creator='x'></gpx>") == "gpx"
    assert gr._file_kind(b"<html>no</html>") is None


def _month(runtime, items) -> None:
    runtime.raw.put(
        source="intervals_icu",
        dataset="activities",
        item_key="2026-12",
        payload=json.dumps(items).encode(),
        content_type="application/json",
    )


def _wire(runtime, monkeypatch, icu, api) -> None:
    monkeypatch.setattr(timeutil, "utc_now", lambda: NOW)
    monkeypatch.setattr(gr, "utc_now", lambda: NOW)
    monkeypatch.setattr(gr, "_connected", lambda rt: True)
    monkeypatch.setattr(gr, "_icu_ready", lambda rt: True)
    monkeypatch.setattr(icu_client.IntervalsIcuClient, "from_env", classmethod(lambda c, **k: icu))
    monkeypatch.setattr(garmin_client, "connect", lambda secrets, **k: api)


def test_switch_off_sends_nothing(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({"r1": FIT}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    _month(runtime, [_item("r1")])
    assert gr.due(runtime) is False
    assert gr.run(runtime) == {"skipped": "off"}
    assert icu.asked == [] and api.uploads == []


def test_run_sends_once_and_only_rides_after_the_switch(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({"r1": FIT, "old": FIT}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _ON)
    _month(runtime, [_item("r1"), _item("old", SINCE - timedelta(days=2))])
    assert gr.run(runtime)["sent"] == 1
    assert len(api.uploads) == 1
    again = gr.run(runtime)
    assert again["sent"] == 0 and len(api.uploads) == 1


def test_a_switch_without_a_time_starts_now(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({"r1": FIT}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, {gr.PREF: {"garmin": {"on": True}}})
    _month(runtime, [_item("r1")])
    assert gr.run(runtime)["sent"] == 0
    assert gr.since_of(runtime.settings.data_dir).date().isoformat() == "2026-12-10"


def test_a_failure_is_in_the_ledger_and_retried_later(runtime, monkeypatch) -> None:
    class Down(FakeGarmin):
        def upload_activity(self, path):
            raise RuntimeError("Garmin is down")

    icu, api = FakeIcu({"r1": FIT}), Down()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _ON)
    _month(runtime, [_item("r1")])
    assert gr.run(runtime)["failed"] == 1
    assert "down" in _state(runtime)["error"]
    assert gr.run(runtime)["failed"] == 0  # not again within the hour
    monkeypatch.setattr(gr, "utc_now", lambda: NOW + timedelta(hours=2))
    assert gr.run(runtime)["failed"] == 1


def test_the_client_reads_the_file_and_unpacks_it() -> None:
    import gzip

    def exchange(method, url, query, headers, body):
        assert url.endswith("/activity/a1/file") and method == "GET"
        return 200, {}, gzip.compress(FIT)

    client = icu_client.IntervalsIcuClient("key", "i1", exchange=exchange, interval=0)
    assert client.activity_file("a1") == FIT

    missing = icu_client.IntervalsIcuClient(
        "key", "i1", exchange=lambda *a: (404, {}, b"no"), interval=0
    )
    assert missing.activity_file("a1") is None


def test_switching_on_starts_the_clock_and_card_shows_counts(runtime) -> None:
    gr.set_enabled(runtime.settings.data_dir, True, NOW)
    assert gr.since_of(runtime.settings.data_dir) == NOW
    api = FakeGarmin()
    _send(runtime, _ride(), FakeIcu({"r1": FIT}), api)
    card = gr.card(runtime.engine, runtime.settings.data_dir, True)
    assert card["on"] and card["sent"] == 1 and card["items"][0]["removable"] is True


def test_remove_deletes_only_what_was_sent(runtime) -> None:
    api = FakeGarmin()
    _send(runtime, _ride(), FakeIcu({"r1": FIT}), api)
    assert gr.remove(runtime.engine, "r1", lambda: api) is True
    assert api.deleted == [7002] and _state(runtime)["state"] == "removed"
    assert gr.remove(runtime.engine, "r1", lambda: api) is False  # not twice
    assert gr.remove(runtime.engine, "never-sent", lambda: api) is False
    assert api.deleted == [7002]


def test_a_skipped_ride_is_never_deleted(runtime) -> None:
    api = FakeGarmin([{"activityId": 1, "startTimeGMT": "2026-12-09 19:30:00", "duration": 3600.0}])
    _send(runtime, _ride(), FakeIcu({"r1": FIT}), api)
    assert gr.remove(runtime.engine, "r1", lambda: api) is False
    assert api.deleted == []


def test_the_portal_switch_and_undo(runtime, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    api = FakeGarmin()
    monkeypatch.setattr(garmin_client, "connect", lambda secrets, **k: api)
    _send(runtime, _ride(), FakeIcu({"r1": FIT}), api)
    client = TestClient(create_portal_app(runtime), base_url=HOST)
    reply = client.post("/api/prefs", json={"changes": {"garmin_rides": True}}, headers=WRITE)
    assert reply.status_code == 200 and gr.enabled(runtime.settings.data_dir)
    assert gr.since_of(runtime.settings.data_dir) is not None
    assert (
        client.post("/api/garmin_rides/remove", json={"id": "nope"}, headers=WRITE).status_code
        == 404
    )
    assert (
        client.post("/api/garmin_rides/remove", json={"id": "r1"}, headers=WRITE).status_code == 200
    )
    assert api.deleted == [7002]


def test_no_share_link_reaches_the_switch_or_the_undo() -> None:
    from vibesynergy.portal import share

    everything = share.Share("x", "t", (share.ALL,), True)
    for method, path in (
        ("POST", "/prefs"),
        ("POST", "/garmin_rides/remove"),
        ("GET", "/garmin_rides/remove"),
    ):
        assert not everything.allows(method, path), (method, path)


def test_the_same_session_recorded_by_a_bike_computer_is_a_duplicate() -> None:
    """A bike computer started about 6.5 minutes earlier and ran about 5 % longer: the same
    session, so the indoor app's file is not sent."""
    computer = START - timedelta(seconds=394)
    assert gr.same_ride(START, 7204, computer, 7588) is True
    assert gr.same_ride(computer, 7588, START, 7204) is True


def test_a_separate_ride_the_same_day_is_not_a_duplicate() -> None:
    assert gr.same_ride(START, 3600, START + timedelta(hours=3), 3600) is False
    assert gr.same_ride(START, 3600, START + timedelta(minutes=40), 3600) is False  # 20 min shared


def test_a_recording_that_started_earlier_is_found_in_what_vibesynergy_read(runtime) -> None:
    stored = runtime.raw.put(
        source="garmin",
        dataset="activities",
        item_key="8",
        payload=b"{}",
        content_type="application/json",
    )
    with runtime.engine.begin() as conn:
        conn.execute(
            activity.insert().values(
                source="garmin",
                source_id="8",
                subject_id=1,
                start_utc=START - timedelta(seconds=394),
                local_date=START.date(),
                sport="indoor_cycling",
                elapsed_s=3600 * 1.05,
                extra={},
                raw_item_id=stored.id,
                updated_at=NOW,
            )
        )
    assert gr._read_has(runtime.engine, {"start": START, "elapsed_s": 3600.0}) is True


# Any source (#559) --------------------------------------------------------------------------


def _row(
    runtime,
    source,
    source_id,
    start,
    elapsed=3600.0,
    raw_payload=b"{}",
    dataset="activities",
    **values,
):
    stored = runtime.raw.put(
        source=source,
        dataset=dataset,
        item_key=f"{source_id}",
        payload=raw_payload,
        content_type="application/octet-stream",
    )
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
                raw_item_id=stored.id,
                updated_at=NOW,
                **{"sport": "cycling", "extra": {}, **values},
            )
        )


def test_the_old_switch_moves_to_the_target_with_its_since_time(runtime) -> None:
    folder = runtime.settings.data_dir
    path = prefs.path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"garmin_rides": True, "garmin_rides_since": SINCE.isoformat(), "language": "nl"}
        )
    )
    assert gr.enabled(folder) is True and gr.since_of(folder) == SINCE
    assert "garmin_rides" not in prefs.load(folder) and prefs.load(folder)["language"] == "nl"
    prefs.save(folder, {"language": "en"})  # the next save writes the new shape
    stored = json.loads(path.read_text())
    assert stored["sync_targets"] == {"garmin": {"on": True, "since": SINCE.isoformat()}}
    assert "garmin_rides" not in stored and "garmin_rides_since" not in stored
    path.write_text(json.dumps({"garmin_rides": False}))
    assert gr.enabled(folder) is False


def test_an_activity_after_the_switch_from_any_source_is_sent_once(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _ON)
    _row(runtime, "files", "fit-1", START, raw_payload=FIT, dataset="fit")
    _row(runtime, "files", "fit-old", SINCE - timedelta(days=3), raw_payload=FIT, dataset="fit")
    assert gr.run(runtime)["sent"] == 1
    assert api.uploads == [FIT]
    assert _state(runtime, "files:fit-1")["state"] == "sent"
    assert gr.run(runtime)["sent"] == 0 and len(api.uploads) == 1


def test_a_bike_computer_recording_6_minutes_earlier_and_5_percent_longer_is_skipped(
    runtime, monkeypatch
) -> None:
    computer = {
        "activityId": 5,
        "startTimeGMT": (START - timedelta(minutes=6)).strftime("%Y-%m-%d %H:%M:%S"),
        "duration": 3600 * 1.05,
    }
    icu, api = FakeIcu({"r1": FIT}), FakeGarmin([computer])
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _ON)
    _month(runtime, [_item("r1")])
    assert gr.run(runtime)["skipped"] == 1
    assert api.uploads == [] and _state(runtime)["state"] == "skipped"


def test_a_separate_activity_the_same_day_is_sent(runtime, monkeypatch) -> None:
    morning = {
        "activityId": 5,
        "startTimeGMT": (START - timedelta(hours=9)).strftime("%Y-%m-%d %H:%M:%S"),
        "duration": 3600.0,
    }
    icu, api = FakeIcu({"r1": FIT}), FakeGarmin([morning])
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _ON)
    _month(runtime, [_item("r1")])
    assert gr.run(runtime)["sent"] == 1 and len(api.uploads) == 1


def test_a_strava_only_activity_is_no_file_and_other_sources_do_not_double_it(
    runtime, monkeypatch
) -> None:
    icu, api = FakeIcu({"r1": FIT}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _ON)
    _row(runtime, "strava", "1234567", START + timedelta(hours=3))
    # The same ride on Strava and intervals.icu: sent once, from the copy with the file.
    _row(runtime, "strava", "7654321", START + timedelta(seconds=20))
    _month(runtime, [_item("r1")])
    result = gr.run(runtime)
    assert result["sent"] == 1 and result["no_file"] == 1
    assert _state(runtime, "strava:1234567")["state"] == "no_file"
    assert _state(runtime, "strava:7654321") is None
    assert len(api.uploads) == 1
    item = {i["id"]: i for i in gr.card(runtime.engine, runtime.settings.data_dir, True)["items"]}
    assert (
        item["strava:1234567"]["state"] == "no_file"
        and item["strava:1234567"]["source"] == "strava"
    )
    assert item["r1"]["source"] == "intervals_icu"


def test_a_copy_that_turns_up_later_is_not_sent_again(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({"r1": FIT}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _ON)
    _month(runtime, [_item("r1")])
    assert gr.run(runtime)["sent"] == 1
    _row(runtime, "files", "fit-2", START + timedelta(seconds=40), raw_payload=FIT, dataset="fit")
    assert gr.run(runtime)["sent"] == 0 and len(api.uploads) == 1
    assert _state(runtime, "files:fit-2") is None


def test_the_card_is_greyed_without_garmin_and_counts_skipped_and_no_file(runtime) -> None:
    api = FakeGarmin([{"activityId": 1, "startTimeGMT": "2026-12-09 19:30:00", "duration": 3600.0}])
    _send(runtime, _ride(), FakeIcu({"r1": FIT}), api)
    _send(runtime, _ride("s", no_file=True, start=START + timedelta(hours=5)), FakeIcu({}), api)
    card = gr.card(runtime.engine, runtime.settings.data_dir, False)
    assert card["garmin_ready"] is False and card["on"] is False
    assert card["skipped"] == 2 and card["sent"] == 0 and card["target"] == "garmin"
    assert gr.due(runtime) is False


def test_the_portal_sets_the_target_and_refuses_unknown_ones(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    client = TestClient(create_portal_app(runtime), base_url=HOST)
    on = {"changes": {"sync_targets": {"garmin": {"on": True, "since": "2020-01-01T00:00:00Z"}}}}
    assert client.post("/api/prefs", json=on, headers=WRITE).status_code == 200
    assert gr.enabled(runtime.settings.data_dir)
    assert gr.since_of(runtime.settings.data_dir).year != 2020  # the clock is the switch's own
    other = {"changes": {"sync_targets": {"strava": {"on": True}}}}
    assert client.post("/api/prefs", json=other, headers=WRITE).status_code == 422
    legacy = {"changes": {"garmin_rides": False}}
    assert client.post("/api/prefs", json=legacy, headers=WRITE).status_code == 200
    assert not gr.enabled(runtime.settings.data_dir)


# Strava-only activities, built into a file (opt-in) --------------------------------------------

_STRAVA_ON = {gr.PREF: {"garmin": {"on": True, "since": SINCE.isoformat(), "strava": True}}}


def _strava_streams(runtime, fit_id="strava-1234567", start=START, seconds=3600) -> None:
    from vibesynergy.model import Stream

    times = [start + timedelta(seconds=i) for i in range(0, seconds, 10)]
    n = len(times)
    runtime.parquet.write_stream(
        Stream(
            fit_id,
            {
                "t": times,
                "lat": [52.0 + i * 1e-4 for i in range(n)],
                "lon": [5.0] * n,
                "hr": [130.0] * n,
                "power": [200.0] * n,
                "dist": [i * 80.0 for i in range(n)],
                "moving": [1.0] * n,
            },
        )
    )


def test_a_strava_only_activity_is_built_into_a_fit_file_when_allowed(runtime, monkeypatch) -> None:
    from vibesynergy.fit.decode import decode

    icu, api = FakeIcu({}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _STRAVA_ON)
    _row(
        runtime,
        "strava",
        "1234567",
        START,
        sport="VirtualRide",
        fit_id="strava-1234567",
        distance_m=28800.0,
        avg_hr=130.0,
        avg_power=200.0,
    )
    _strava_streams(runtime)
    assert gr.run(runtime)["sent"] == 1
    fit = decode(api.uploads[0])
    session = fit.first("session")
    assert fit.file_type == "activity" and len(fit.messages["record"]) == 360
    assert session.get("sport") == "cycling" and session.get("total_distance") == 28800.0
    assert session.get("avg_power") == 200 and fit.first("file_id").get("manufacturer") in (
        "development",
        255,
    )
    row = _state(runtime, "strava:1234567")
    assert row["state"] == "sent" and row["garmin_activity_id"] == 7002
    with runtime.engine.connect() as conn:
        detail = conn.execute(select(audit_log.c.detail)).scalars().all()[-1]
    assert detail["built"] == "strava_streams"
    assert gr.run(runtime)["sent"] == 0 and len(api.uploads) == 1


def test_a_strava_activity_waits_two_hours_after_its_end(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _STRAVA_ON)
    _row(runtime, "strava", "1234567", NOW - timedelta(hours=2), fit_id="strava-1234567")
    _strava_streams(runtime, start=NOW - timedelta(hours=2))
    assert gr.run(runtime) == {"sent": 0, "unverified": 0, "skipped": 0, "no_file": 0, "failed": 0}
    assert api.uploads == [] and _state(runtime, "strava:1234567") is None


def test_a_strava_activity_without_streams_becomes_a_manual_activity(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _STRAVA_ON)
    _row(
        runtime,
        "strava",
        "1234567",
        START,
        sport="Run",
        distance_m=10000.0,
        tz_offset_s=3600,
        extra={"manual": True, "timezone": "(GMT+01:00) Europe/Amsterdam"},
    )
    assert gr.run(runtime)["sent"] == 1
    assert api.uploads == []
    payload = api.manual[0]
    assert payload["activityTypeDTO"] == {"typeKey": "running"}
    assert list(payload["timeZoneUnitDTO"].values()) == ["Europe/Amsterdam"]
    assert payload["accessControlRuleDTO"]["typeKey"] == "private"
    assert payload["summaryDTO"] == {
        "startTimeLocal": "2026-12-09T20:30:00.000",
        "distance": 10000.0,
        "duration": 3600,
    }
    row = _state(runtime, "strava:1234567")
    assert row["state"] == "sent" and row["garmin_activity_id"] == 9001
    item = gr.card(runtime.engine, runtime.settings.data_dir, True)["items"][0]
    assert item["removable"] is True and item["source"] == "strava"


def test_a_strava_activity_garmin_has_is_not_built(runtime, monkeypatch) -> None:
    watch = {"activityId": 5, "startTimeGMT": "2026-12-09 19:30:00", "duration": 3600.0}
    icu, api = FakeIcu({}), FakeGarmin([watch])
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _STRAVA_ON)
    _row(runtime, "strava", "1234567", START, fit_id="strava-1234567")
    _strava_streams(runtime)
    assert gr.run(runtime)["skipped"] == 1
    assert api.uploads == [] and not getattr(api, "manual", [])


def test_the_strava_copy_wins_over_an_intervals_copy_without_a_file(runtime, monkeypatch) -> None:
    icu, api = FakeIcu({}), FakeGarmin()
    _wire(runtime, monkeypatch, icu, api)
    prefs.save(runtime.settings.data_dir, _STRAVA_ON)
    _month(runtime, [_item("r1", source="STRAVA")])
    _row(runtime, "strava", "1234567", START + timedelta(seconds=5), fit_id="strava-1234567")
    _strava_streams(runtime, start=START + timedelta(seconds=5))
    result = gr.run(runtime)
    assert result["sent"] == 1 and result["no_file"] == 0
    assert icu.asked == [] and _state(runtime, "r1") is None


def test_the_portal_sets_the_strava_flag_and_the_card_shows_it(runtime) -> None:
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    client = TestClient(create_portal_app(runtime), base_url=HOST)
    folder = runtime.settings.data_dir
    assert gr.card(runtime.engine, folder, True)["strava"] is False
    change = {"changes": {"sync_targets": {"garmin": {"on": True}}}}
    assert client.post("/api/prefs", json=change, headers=WRITE).status_code == 200
    change = {"changes": {"sync_targets": {"garmin": {"strava": True}}}}
    assert client.post("/api/prefs", json=change, headers=WRITE).status_code == 200
    assert gr.strava_enabled(folder) is True and gr.enabled(folder) is True
    assert gr.card(runtime.engine, folder, True)["strava"] is True
