"""The Garmin backup (#907): the key is checked, encrypted and never returned; it stands in
only while the normal connection fails, reads only, and its rows join Garmin's own."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
import requests
from fastapi.testclient import TestClient
from garminconnect import (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)
from sqlalchemy import select

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import Window, today_in, utc_now
from vibesynergy.derive import unify
from vibesynergy.model import DailyMetric
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import garmin_backup
from vibesynergy.runtime import Runtime
from vibesynergy.sources.garmin import client, personal
from vibesynergy.sources.garmin.backup import KINDS, STATE
from vibesynergy.sources.garmin.client import GarminAuthError
from vibesynergy.store.schema import (
    activity,
    activity_unified,
    daily_metric,
    daily_unified,
    dataset_state,
    sleep_session,
)
from vibesynergy.sync.engine import DatasetResult

KEY = "garmin-personal-secret-0123456789"
TOKEN = "eyJhead.eyJbody.signature"
HOST = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{HOST}:8447"}
SOURCE = personal.SOURCE_ID


class Reply:
    def __init__(self, code: int = 200, body=None) -> None:
        self.status_code = code
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content = self.text.encode()
        self.headers: dict = {}

    def json(self):
        return json.loads(self.text)


@pytest.fixture
def garmin(monkeypatch):
    """A fake Personal API: ``answers`` maps a part of the address to a reply."""
    fake = SimpleNamespace(token=Reply(200, TOKEN), answers={}, calls=[], exchanges=0)

    def post(url, headers, **kwargs):
        assert url == personal.BASE + personal.TOKEN_PATH
        assert kwargs["allow_redirects"] is False
        assert headers["Authorization"] == f"ApiKey {KEY}"
        fake.exchanges += 1
        return fake.token

    def request(self, method, url, headers=None, **kwargs):
        assert method == "GET" and url.startswith(personal.BASE + "/")
        assert kwargs["allow_redirects"] is False
        assert headers["Authorization"] == f"Bearer {TOKEN}" and KEY not in url
        fake.calls.append(url)
        for part, answer in fake.answers.items():
            if part in url:
                return answer.pop(0) if isinstance(answer, list) else answer
        return Reply(404, {})

    monkeypatch.setattr(personal.requests, "post", post)
    monkeypatch.setattr(requests.Session, "request", request)
    return fake


@pytest.fixture
def rt(settings):
    sources = {**settings.sources, "garmin": {"enabled": True, "request_interval": 0}}
    sources[SOURCE] = {"request_interval": 0}
    runtime = Runtime.open(
        replace(settings, sources=sources, server={"public_url": f"https://{HOST}"})
    )
    runtime.migrate()
    SecretStore(runtime.settings.secrets_dir, "garmin").set("tokens", {"tokenstore": "made-up"})
    yield runtime
    runtime.close()


def _ends(rt, days: int = 300) -> date:
    return today_in(rt.settings.timezone) + timedelta(days=days)


def _normal_worked(
    rt, ago: timedelta | None, dataset: str = "sleep", *, tried: timedelta = timedelta()
) -> None:
    """The normal connection last worked ``ago``. Over an hour ago (or never: None) means it
    fails since; the last attempt was ``tried`` ago."""
    at = utc_now() - ago if ago is not None else None
    failed = ago is None or ago > timedelta(hours=1)
    with rt.engine.begin() as conn:
        conn.execute(dataset_state.delete().where(dataset_state.c.source == "garmin"))
        conn.execute(
            dataset_state.insert().values(
                source="garmin",
                dataset=dataset,
                last_success_at=at,
                last_attempt_at=utc_now() - tried,
                last_error="GarminConnectConnectionError: no answer" if failed else None,
            )
        )


def test_the_key_is_checked_encrypted_and_forgotten(rt, garmin) -> None:
    assert garmin_backup.card(rt) == {"state": "none", "expires": None, "days_left": None}
    found = garmin_backup.save(rt, f" {KEY}\n", _ends(rt))
    assert found == {"state": "ready", "expires": _ends(rt).isoformat(), "days_left": 300}
    folder = rt.settings.secrets_dir / SOURCE
    assert KEY.encode() not in (folder / "key.enc").read_bytes()
    assert garmin_backup.remove(rt)["state"] == "none"
    assert not list(folder.glob("*.enc"))


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (Reply(401, ""), "does not accept"),
        (Reply(403, {"error": "invalid key"}), "does not accept"),
        (Reply(200, "<html>sign in</html>"), "could not be reached"),
        (Reply(302, ""), "could not be reached"),
        (Reply(429, ""), "slow down"),
        (Reply(503, ""), "could not be reached"),
    ],
)
def test_a_refused_key_leaves_the_stored_one(rt, garmin, reply, message) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    garmin.token = reply
    with pytest.raises(ValueError, match=message) as error:
        garmin_backup.save(rt, KEY, _ends(rt, 30))
    assert KEY not in str(error.value)
    assert garmin_backup.card(rt)["days_left"] == 300


def test_wrong_input_never_reaches_garmin(rt, garmin) -> None:
    for key in ("", "short", KEY + "\r\nX-Other: 1", "with spaces in the middle of it"):
        with pytest.raises(ValueError, match="whole key"):
            garmin_backup.save(rt, key, _ends(rt))
    for ends in (None, _ends(rt, 0), _ends(rt, 400)):
        with pytest.raises(ValueError, match="date the key ends"):
            garmin_backup.save(rt, KEY, ends)
    assert garmin.exchanges == 0


def test_it_stands_in_after_a_day_and_stops_by_itself(rt, garmin) -> None:
    _normal_worked(rt, timedelta(hours=1))
    garmin_backup.save(rt, KEY, _ends(rt))
    assert not garmin_backup.due(rt)
    assert SOURCE not in rt.registry.enabled_ids()  # no schedule, no "hasn't synced" warning
    assert rt.sync.skip_reason(SOURCE) == "disabled"

    _normal_worked(rt, timedelta(hours=25))
    assert garmin_backup.due(rt)
    assert garmin_backup.run(rt) == {"active": True}
    assert garmin_backup.card(rt)["state"] == "active"
    assert SOURCE in rt.registry.enabled_ids()
    assert [j["payload"]["source"] for j in rt.jobs.recent()] == [SOURCE]
    assert not garmin_backup.due(rt)

    _normal_worked(rt, timedelta(minutes=5))
    assert garmin_backup.due(rt)
    assert garmin_backup.run(rt) == {"active": False}
    assert rt.sync.skip_reason(SOURCE) == "disabled"  # a sync still in the queue ends quietly


def test_a_recorded_failure_is_no_sign_of_life(rt, garmin) -> None:
    """``sync_timestamp`` stores a failed call as its answer, so it does not count."""
    _normal_worked(rt, timedelta(minutes=5), dataset="sync_timestamp")
    garmin_backup.save(rt, KEY, _ends(rt))
    later = utc_now() + timedelta(hours=25)
    assert not garmin_backup.run(rt, later)["active"]
    _normal_worked(rt, None)  # it never worked: a day from saving the key
    assert not garmin_backup.run(rt)["active"]
    _normal_worked(rt, None, tried=timedelta(hours=-25))
    assert garmin_backup.run(rt)["active"]


def test_silence_without_a_failure_is_no_reason(rt, garmin) -> None:
    """After a day in which this service itself was off, the normal connection goes first."""
    garmin_backup.save(rt, KEY, _ends(rt))
    _normal_worked(rt, timedelta(hours=1))
    assert not garmin_backup.run(rt, utc_now() + timedelta(days=3))["active"]
    # Also when its last attempt before that day failed.
    _normal_worked(rt, timedelta(hours=72), tried=timedelta(hours=70))
    assert not garmin_backup.run(rt)["active"]


@pytest.mark.parametrize(
    ("error", "stands_in"),
    [
        (GarminConnectAuthenticationError("signed out"), True),
        (GarminConnectTooManyRequestsError("slow down"), True),
        (GarminConnectConnectionError("API Error 403"), True),
        (GarminAuthError("not logged in"), False),
    ],
)
def test_every_kind_of_failure_of_a_real_sync(rt, garmin, monkeypatch, error, stands_in) -> None:
    """A refused login ends the sync at its first dataset, which is none of the watched ones."""
    old = utc_now() - timedelta(days=2)
    rows = [{"source": "garmin", "dataset": d, "last_success_at": old} for d in ("sleep", "hrv")]
    with rt.engine.begin() as conn:
        conn.execute(dataset_state.insert(), rows)
    assert garmin_backup.save(rt, KEY, _ends(rt))["state"] == "ready"

    def connect(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(client, "connect", connect)
    rt.sync.sync("garmin")
    assert garmin_backup.due(rt) is stands_in
    assert garmin_backup.run(rt)["active"] is stands_in


def test_a_disconnected_garmin_stays_disconnected(rt, garmin) -> None:
    _normal_worked(rt, timedelta(hours=48))
    assert garmin_backup.save(rt, KEY, _ends(rt))["state"] == "active"
    SecretStore(rt.settings.secrets_dir, "garmin").delete("tokens")
    assert garmin_backup.run(rt) == {"active": False}
    assert garmin_backup.card(rt)["state"] == "off"


def test_it_leaves_out_what_is_switched_off_for_garmin(rt, garmin) -> None:
    source = rt.registry.get(SOURCE, require_enabled=False)
    assert [s.name for s in source.sync_datasets()] == list(KINDS)
    garmin_backup.save(rt, KEY, _ends(rt))
    rt.settings.sources["garmin"]["datasets"] = ["hrv", "gear", "body_composition"]
    assert [s.name for s in source.sync_datasets()] == ["hrv", "weigh_ins"]
    _normal_worked(rt, timedelta(hours=30), dataset="hrv")
    assert garmin_backup.run(rt)["active"]
    _normal_worked(rt, timedelta(minutes=5), dataset="hrv")
    assert not garmin_backup.run(rt)["active"]


def test_an_unreadable_state_stops_only_the_backup(rt, garmin) -> None:
    _normal_worked(rt, timedelta(hours=48))
    garmin_backup.save(rt, KEY, _ends(rt))
    (rt.settings.secrets_dir / SOURCE / f"{STATE}.enc").write_bytes(b"damaged")
    assert "garmin" in rt.registry.enabled_ids() and SOURCE not in rt.registry.enabled_ids()
    portal = TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447")
    assert portal.get("/api/settings").status_code == 200
    assert garmin_backup.save(rt, KEY, _ends(rt))["state"] == "active"
    (rt.settings.secrets_dir / SOURCE / f"{personal.KEY}.enc").write_bytes(b"damaged")
    assert garmin_backup.card(rt)["state"] == "none"
    assert garmin_backup.run(rt) == {"active": False}
    assert SOURCE not in rt.registry.enabled_ids()


def test_not_while_garmin_is_switched_off_or_the_key_ended(rt, garmin, monkeypatch) -> None:
    _normal_worked(rt, timedelta(hours=48))
    garmin_backup.save(rt, KEY, _ends(rt))
    assert garmin_backup.card(rt)["state"] == "active"
    rt.settings.sources["garmin"]["enabled"] = False
    assert garmin_backup.run(rt) == {"active": False}
    assert garmin_backup.card(rt)["state"] == "off"
    rt.settings.sources["garmin"]["enabled"] = True
    assert garmin_backup.run(rt) == {"active": True}
    ended = _ends(rt) + timedelta(days=1)
    monkeypatch.setattr(garmin_backup, "today_in", lambda _tz: ended)
    assert garmin_backup.run(rt) == {"active": False}
    assert garmin_backup.card(rt)["state"] == "expired"


def test_the_daily_check_tells_a_refused_key_from_an_unreachable_garmin(rt, garmin) -> None:
    _normal_worked(rt, timedelta(hours=1))
    garmin_backup.save(rt, KEY, _ends(rt))
    later = utc_now() + timedelta(hours=24, minutes=1)
    for reply in (Reply(503, ""), Reply(403, "error code: 1020"), Reply(302, "")):
        garmin.token = reply
        assert garmin_backup.due(rt, later)
        garmin_backup.run(rt, later)
        assert garmin_backup.card(rt)["state"] == "ready"
        assert not garmin_backup.due(rt, later)
        later += timedelta(hours=1)
    garmin.token = Reply(401, "")
    garmin_backup.run(rt, later)
    assert garmin_backup.card(rt)["state"] == "refused"
    assert not garmin_backup.due(rt, later + timedelta(hours=23))
    garmin.token = Reply(200, TOKEN)  # Garmin was wrong: the next daily check finds out
    garmin_backup.run(rt, later + timedelta(hours=24))
    assert garmin_backup.card(rt)["state"] == "ready"


def test_the_session_reads_only_and_only_from_its_own_host(rt, garmin) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    api = personal.connect(personal.store(rt.settings.secrets_dir))
    asked = garmin.exchanges
    with pytest.raises(ValueError, match="only reads"):
        api.client.post("connectapi", "/weight-service/user-weight", json={})
    with pytest.raises(ValueError, match="own host"):
        api.client.connectapi("https://other.garmin.com/x")
    assert garmin.calls == []
    garmin.answers["/hrv-service"] = [Reply(401, {}), Reply(200, {"ok": 1})]
    assert api.connectapi("/hrv-service/hrv/2031-01-01") == {"ok": 1}
    assert garmin.exchanges == asked + 2  # the first token, and a new one after the 401


def test_a_refused_key_stops_the_sync_without_quoting_it(rt, garmin) -> None:
    _normal_worked(rt, timedelta(hours=25))
    garmin_backup.save(rt, KEY, _ends(rt))
    garmin.token = Reply(401, "")
    results = rt.sync.sync(SOURCE)
    assert len(results) == 1 and "does not accept this key" in results[0].error
    assert KEY not in results[0].error


def test_what_it_fetches_is_stored_under_its_own_name(rt, garmin) -> None:
    _normal_worked(rt, timedelta(hours=25))
    garmin_backup.save(rt, KEY, _ends(rt))
    day = date(2031, 3, 4)
    garmin.answers["/hrv-service/hrv"] = Reply(
        200, {"hrvSummary": {"calendarDate": "2031-03-04", "lastNightAvg": 51}}
    )
    source = rt.registry.get(SOURCE)
    result = rt.sync.sync_dataset(source, source.dataset("hrv"), Window(day, day))
    assert result.error is None and result.records
    unify.rebuild(rt.engine)
    with rt.engine.connect() as conn:
        row = conn.execute(
            select(daily_unified.c.value, daily_unified.c.source).where(
                daily_unified.c.metric == "hrv.night_avg"
            )
        ).one()
    assert tuple(row) == (51, SOURCE)


DAY = date(2031, 3, 4)


def _fetched(rt, garmin, dataset: str, window: Window | None = None) -> dict[str, float]:
    """Fetch and map one kind of data; the day values it gave."""
    source = rt.registry.get(SOURCE, require_enabled=False)
    result = rt.sync.sync_dataset(source, source.dataset(dataset), window or Window(DAY, DAY))
    assert result.error is None and not result.normalise_errors
    with rt.engine.connect() as conn:
        rows = conn.execute(select(daily_metric.c.metric, daily_metric.c.value)).all()
    return {metric: value for metric, value in rows}


def test_the_day_summary_in_its_own_shape(rt, garmin) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    other = {"calendarDate": "2031-03-03", "heartRate": {"restingValue": 99}}
    entry = {
        "calendarDate": "2031-03-04",
        "calories": {"burnedActive": 500, "burnedTotal": 2500},
        "heartRate": {"minValue": 41, "maxValue": 150, "restingValue": 47},
        "intensityMinutes": {"moderate": 10, "vigorous": 20},
        "stress": {"avgLevel": -1, "restDurationInMillis": 3_600_000},
        "bodyBattery": {"minValue": 20, "maxValue": 90},
        "pulseOx": {"avgValue": 96},
        "jetLag": {},
    }
    garmin.answers["/v2/dailysummaries"] = Reply(200, {"data": [other, entry]})
    garmin.answers["/stats/steps/daily"] = Reply(
        200, [{"calendarDate": "2031-03-04", "totalSteps": 8000, "totalDistance": 6100}]
    )
    found = _fetched(rt, garmin, "user_summary")
    assert found["hr.resting"] == 47 and found["daily.steps"] == 8000
    assert found["daily.distance"] == 6100 and found["recovery.body_battery.max"] == 90
    assert found["recovery.stress.rest_minutes"] == 60 and found["spo2.avg"] == 96
    assert "recovery.stress.avg" not in found  # -1: not measured


def test_the_night_without_the_course_of_its_stages(rt, garmin) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    night = {
        "id": 7,
        "calendarDate": "2031-03-04",
        "sleepTimeSeconds": 27000,
        "deepSleepSeconds": 5400,
        "sleepStartTimestampGMT": 1_930_000_000_000,
        "sleepEndTimestampGMT": 1_930_027_000_000,
        "sleepScores": {"overall": {"value": 81}},
    }
    garmin.answers["/dailySleepSummariesByDate"] = Reply(200, [night])
    found = _fetched(rt, garmin, "sleep")
    assert found["sleep.duration"] == 27000 and found["sleep.score"] == 81
    with rt.engine.connect() as conn:
        assert conn.execute(select(sleep_session.c.source)).scalars().all() == [SOURCE]


def test_a_day_without_data_is_no_error(rt, garmin) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    garmin.answers = {
        "/v2/dailysummaries": Reply(200, {"data": []}),
        "/steps/daily": Reply(200, []),
    }
    assert _fetched(rt, garmin, "user_summary") == {}
    garmin.answers = {}  # and Garmin's "not found"
    for name in ("sleep", "heart_rate", "hrv", "max_metrics", "weigh_ins"):
        assert _fetched(rt, garmin, name) == {}


def test_weigh_ins_and_heart_rate(rt, garmin) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    weighed = {"samplePk": 5, "calendarDate": "2031-03-04", "date": 1_930_000_000_000}
    weighed |= {"timestampGMT": 1_930_000_000_000, "weight": 70500.0, "bmi": None}
    garmin.answers["/weight-service/weight/range"] = Reply(
        200, {"dailyWeightSummaries": [{"allWeightMetrics": [weighed]}]}
    )
    garmin.answers["/dailyHeartRate"] = Reply(200, {"heartRateValues": [[1_930_000_000_000, 60]]})
    assert _fetched(rt, garmin, "weigh_ins")["body.weight"] == 70.5
    _fetched(rt, garmin, "heart_rate")


def test_an_activity_comes_with_its_own_record_only(rt, garmin) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    listed = {
        "activityId": 99,
        "activityName": "Morning Run",
        "startTimeGMT": "2031-03-04 07:00:00",
        "startTimeLocal": "2031-03-04 08:00:00",
        "activityType": {"typeKey": "running"},
        "duration": 1800.0,
        "distance": 5000.0,
    }
    garmin.answers["/search/activities"] = [Reply(200, [listed]), Reply(200, [])]
    garmin.answers["/activity-service/activity/99"] = Reply(200, {"activityId": 99})
    _fetched(rt, garmin, "activities")
    with rt.engine.connect() as conn:
        row = conn.execute(select(activity.c.source, activity.c.source_id)).one()
    assert tuple(row) == (SOURCE, "99")
    assert not [c for c in garmin.calls if "splits" in c or "weather" in c]


def test_every_kind_exists_and_only_known_ones_are_mapped(rt) -> None:
    source = rt.registry.get(SOURCE, require_enabled=False)
    assert [d.name for d in source.sync_datasets()] == list(KINDS)
    assert set(source.mappers()) <= set(KINDS)
    # An outage months later starts near today.
    old = Window(date(2020, 1, 1), date(2020, 2, 1))
    rt.sync.record_state(DatasetResult(SOURCE, "hrv", old), utc_now())
    window = rt.sync.plan_window(SOURCE, source.dataset("hrv"))
    assert window.end - window.start == timedelta(days=14)


def test_garmins_own_copy_wins_and_the_backup_is_the_same_workout(rt) -> None:
    from test_unify import _act, _put

    _put(rt, SOURCE, _act("1", name="Morning Ride", calories=800.0))
    _put(rt, SOURCE, DailyMetric(date(2031, 3, 4), "sleep.score", 70, "score"))
    unify.rebuild(rt.engine)
    with rt.engine.connect() as conn:
        assert conn.execute(select(activity_unified.c.primary_source)).scalars().all() == [SOURCE]
    _put(rt, "garmin", _act("1", name="Morning Ride", avg_power=210.0))
    _put(rt, "garmin", DailyMetric(date(2031, 3, 4), "sleep.score", 72, "score"))
    unify.rebuild(rt.engine)
    with rt.engine.connect() as conn:
        (ride,) = conn.execute(select(activity_unified)).mappings().all()
        assert ride["group_id"] == "garmin:1" and ride["calories"] == 800
        assert conn.execute(select(daily_unified.c.value)).scalar_one() == 72


def test_the_backup_follows_garmin_in_every_order() -> None:
    assert unify.with_backup(["withings", "garmin", "files"]) == [
        "withings",
        "garmin",
        SOURCE,
        "files",
    ]
    assert unify.with_backup(["withings"]) == ["withings"]
    assert unify.source_order("sleep.score", {"sleep.": ["garmin", "withings"]}) == [
        "garmin",
        SOURCE,
        "withings",
    ]


def test_the_portal_never_returns_the_key(rt, garmin) -> None:
    client = TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447")
    body = {"api_key": KEY, "expires": _ends(rt).isoformat()}
    saved = client.post("/api/sources/garmin/backup", json=body, headers=WRITE)
    assert saved.status_code == 200 and saved.json()["data"]["state"] == "ready"
    page = client.get("/api/settings")
    rows = {s["id"]: s for s in page.json()["data"]["sources"]}
    assert rows["garmin"]["backup"]["state"] == "ready" and SOURCE not in rows
    bad = client.post(
        "/api/sources/garmin/backup", json={**body, "expires": "2001-01-01"}, headers=WRITE
    )
    assert bad.status_code in (400, 422)
    for reply in (saved, page, bad):
        assert KEY not in reply.text
    gone = client.post("/api/sources/garmin/backup/remove", headers=WRITE)
    assert gone.json()["data"]["state"] == "none"
    assert personal.store(rt.settings.secrets_dir).get(STATE) is None


def test_last_normal_is_in_utc(rt) -> None:
    _normal_worked(rt, timedelta(hours=3))
    at, failed = garmin_backup.normal_state(rt)
    assert failed is not None and failed > at
    assert at is not None and at.tzinfo is not None
    assert abs(datetime.now(UTC) - at - timedelta(hours=3)) < timedelta(minutes=1)


def _ran(rt, *numbers: str) -> None:
    from test_unify import _act, _put

    for number in numbers:
        _put(rt, "garmin", _act(number, name="Morning Run"))


def _listed(*numbers: int) -> Reply:
    return Reply(200, [{"activityId": n} for n in numbers])


def test_a_key_of_another_account_is_not_saved(rt, garmin) -> None:
    _ran(rt, "101", "102")
    garmin.answers["/search/activities"] = [_listed(900), Reply(200, [])]
    with pytest.raises(ValueError, match="another Garmin account"):
        garmin_backup.save(rt, KEY, _ends(rt))
    assert garmin_backup.card(rt)["state"] == "none"
    garmin.answers["/search/activities"] = Reply(503, "")  # not known is not saved either
    with pytest.raises(ValueError, match="could not be reached"):
        garmin_backup.save(rt, KEY, _ends(rt))
    # One of the latest is enough: another may be deleted at Garmin.
    garmin.answers["/search/activities"] = [_listed(102, 900), Reply(200, [])]
    assert garmin_backup.save(rt, KEY, _ends(rt))["state"] == "ready"


def test_a_key_removed_during_the_check_stays_removed(rt, garmin, monkeypatch) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    ask = personal.token_for

    def then_he_removes(key, *rest):
        found = ask(key, *rest)
        garmin_backup.remove(rt)
        return found

    monkeypatch.setattr(personal, "token_for", then_he_removes)
    with pytest.raises(ValueError, match="in the meantime"):
        garmin_backup.save(rt, KEY, _ends(rt, 30))
    assert garmin_backup.card(rt)["state"] == "none"


def test_a_disconnected_garmin_is_not_asked_again(rt, garmin) -> None:
    """No daily check, and a sync that was already waiting or running brings nothing in."""
    _normal_worked(rt, timedelta(hours=48))
    garmin_backup.save(rt, KEY, _ends(rt))
    source = rt.registry.get(SOURCE)
    client_ = TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447")
    assert client_.post("/api/sources/garmin/disconnect", headers=WRITE).status_code == 200
    asked = (garmin.exchanges, len(garmin.calls))
    assert rt.sync.skip_reason(SOURCE) == "disabled"
    with pytest.raises(personal.GarminKeyError):
        source.api.connectapi("/hrv-service/hrv/2031-01-01")
    later = utc_now() + timedelta(hours=25)
    assert garmin_backup.run(rt, later) == {"active": False}
    assert not garmin_backup.due(rt, later)
    assert (garmin.exchanges, len(garmin.calls)) == asked


def test_a_malformed_request_does_not_quote_what_was_sent(rt, garmin) -> None:
    client_ = TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447")
    for body in ([KEY], KEY, {"api_key": [KEY]}, {"api_key": KEY, "expires": KEY}):
        reply = client_.post("/api/sources/garmin/backup", json=body, headers=WRITE)
        assert reply.status_code == 422 and KEY not in reply.text
        assert reply.json()["detail"][0]["msg"]


def test_the_day_summary_without_steps_keeps_the_rest(rt, garmin) -> None:
    garmin_backup.save(rt, KEY, _ends(rt))
    entry = {"calendarDate": "2031-03-04", "heartRate": {"restingValue": 47}}
    garmin.answers["/v2/dailysummaries"] = Reply(200, {"data": [entry]})
    assert _fetched(rt, garmin, "user_summary")["hr.resting"] == 47


def test_weight_alone_under_its_other_name_counts(rt, garmin) -> None:
    rt.settings.sources["garmin"]["datasets"] = ["body_composition"]
    garmin_backup.save(rt, KEY, _ends(rt))
    _normal_worked(rt, timedelta(hours=30), dataset="body_composition")
    assert garmin_backup.run(rt)["active"]


def test_a_key_refused_in_a_sync_shows_at_once(rt, garmin) -> None:
    _normal_worked(rt, timedelta(hours=25))
    garmin_backup.save(rt, KEY, _ends(rt))
    assert not garmin_backup.due(rt)
    garmin.token = Reply(401, "")
    rt.sync.sync(SOURCE)
    assert garmin_backup.due(rt)
    assert garmin_backup.run(rt) == {"active": False}
    assert garmin_backup.card(rt)["state"] == "refused" and not garmin_backup.due(rt)
