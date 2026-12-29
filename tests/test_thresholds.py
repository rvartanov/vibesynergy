"""Training → Zones & thresholds: zones, platforms, edits, proposals and pushes.

Garmin and intervals.icu are fakes here; nothing reaches the network.
"""

from __future__ import annotations

import itertools
import json
import re
from datetime import date, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_workouts, threshold_push, thresholds
from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient, IntervalsIcuError
from vibesynergy.store.schema import audit_log, raw_item, zone_set

WRITE = {"x-vibesynergy": "portal", "origin": "http://127.0.0.1:8447"}
TODAY = date(2026, 11, 1)


def _client(runtime) -> TestClient:
    return TestClient(create_portal_app(runtime), base_url="http://127.0.0.1:8447")


def _icu_settings(**bike) -> list[dict]:
    ride = {
        "id": 11,
        "types": ["Ride", "VirtualRide"],
        "ftp": 300,
        "lthr": 140,
        "max_hr": 190,
        "hr_zones": [113, 124, 130, 138, 142, 148, 190],
        "hr_zone_names": ["a", "b", "c", "d", "e", "f", "g"],
        "updated": "2026-03-01T07:40:00Z",
    }
    ride.update(bike)
    return [
        ride,
        {"id": 12, "types": ["Run"], "lthr": 170, "max_hr": 190, "threshold_pace": 3.0, "ftp": 400},
        {"id": 13, "types": ["Swim"], "lthr": 150, "max_hr": 190, "threshold_pace": 0.6667},
    ]


def _garmin_zone(runtime, kind: str, sport: str, boundaries, threshold, max_value=None) -> None:
    now = utc_now()
    raw_id = f"raw-{kind}-{sport}"
    with runtime.engine.begin() as conn:
        conn.execute(
            raw_item.insert().values(
                id=raw_id,
                source="garmin",
                dataset=f"{kind}_zones",
                item_key=raw_id,
                sha256="0" * 64,
                content_type="application/json",
                size=2,
                request={},
                fetched_at=now,
                last_seen_at=now,
                is_current=True,
            )
        )
        conn.execute(
            zone_set.insert().values(
                source="garmin",
                kind=kind,
                sport=sport,
                valid_from=TODAY,
                subject_id=1,
                boundaries=boundaries,
                threshold=threshold,
                max_value=max_value,
                extra={},
                raw_item_id=raw_id,
                updated_at=now,
            )
        )


# Zones --------------------------------------------------------------------------------------


def test_friel_heart_rate_zones_match_the_agreed_plan() -> None:
    bike = thresholds.hr_zones("bike", 140, 190)
    run = thresholds.hr_zones("run", 170, 190)
    assert thresholds.hr_upper_bounds(bike) == [113, 124, 130, 138, 142, 148, 190]
    assert thresholds.hr_upper_bounds(run) == [144, 151, 159, 168, 173, 180, 190]
    assert [z["label"] for z in bike] == ["1", "2", "3", "4", "5a", "5b", "5c"]
    assert bike[1] == {"zone": 2, "label": "2", "low": 114, "high": 124}
    # Garmin has five zones: Friel 5a-5c become its zone 5, starting just above Z4.
    assert thresholds.garmin_hr_floors(bike) == [114, 125, 131, 139]


def test_power_and_pace_zones() -> None:
    power = thresholds.power_zones(300)
    assert [z["high"] for z in power] == [165, 225, 270, 315, 360, 450, None]
    assert thresholds.garmin_power_floors(300) == [0, 165, 225, 270, 315, 360, 450]
    swim = thresholds.pace_zones("swim", 150)
    assert swim[3]["fast"] == 150  # zone 4 ends at CSS
    run = thresholds.pace_zones("run", 330)
    assert run[0] == {"zone": 1, "label": "1", "slow": None, "fast": 426}
    assert run[-1]["fast"] is None


def test_values_in_other_units_are_converted() -> None:
    assert thresholds.canonical("swim", "threshold_pace") == ("swim", "css")
    assert thresholds.to_canonical("swim", "css", 0.6667, "m/s") == 150.0
    assert thresholds.to_canonical("run", "threshold_pace", 5.5, "min/km") == 330.0
    with pytest.raises(ValueError):
        thresholds.validate("bike", "ftp", 2000)
    with pytest.raises(ValueError):
        thresholds.validate("bike", "css", 120)


# Overview -------------------------------------------------------------------------------------


def test_overview_shows_plan_platforms_and_mismatches(runtime) -> None:
    thresholds.set_value(runtime.engine, sport="bike", metric="ftp", value=300, today=TODAY)
    thresholds.set_value(runtime.engine, sport="bike", metric="lthr", value=140, today=TODAY)
    thresholds.set_value(runtime.engine, sport="bike", metric="max_hr", value=190, today=TODAY)
    _garmin_zone(runtime, "hr", "cycling", [100, 120, 130, 140, 150, 188], 145, 188)
    _garmin_zone(runtime, "power", "cycling", [0, 160, 220, 260, 300, 350, 440], 290)
    data = thresholds.overview(
        runtime.engine, today=TODAY, icu_settings=lambda: _icu_settings(lthr=155)
    )
    bike = next(s for s in data["sports"] if s["sport"] == "bike")
    ftp = next(m for m in bike["metrics"] if m["metric"] == "ftp")
    assert ftp["plan"]["value"] == 300 and ftp["plan"]["method"] == "manual"
    assert ftp["garmin"] == 290 and ftp["intervals"] == 300
    found = {(m["platform"], m["metric"]): m for m in bike["mismatches"]}
    assert found[("garmin", "ftp")]["platform_value"] == 290
    assert found[("garmin", "lthr")]["plan_value"] == 140
    assert found[("intervals", "lthr")]["platform_value"] == 155
    assert ("intervals", "hr_zones") not in found  # same zones as the plan
    assert ("garmin", "hr_zones") in found
    assert bike["zones"]["hr"]["model"] == "friel"
    assert data["zwift"]["ftp"] == 300
    assert data["intervals"]["ok"] is True


def test_overview_survives_intervals_icu_being_down(runtime) -> None:
    def down():
        raise IntervalsIcuError("timeout")

    data = thresholds.overview(runtime.engine, today=TODAY, icu_settings=down)
    assert data["intervals"] == {"ok": False, "error": "unavailable", "connected": True}
    assert [s["sport"] for s in data["sports"]] == ["bike", "run", "swim"]


def test_overview_does_not_warn_when_intervals_icu_was_never_connected(runtime) -> None:
    """Never connected is no failure: the page must not say it "could not be reached"."""
    data = thresholds.overview(runtime.engine, today=TODAY)
    assert data["intervals"] == {"ok": False, "error": None, "connected": False}


def test_overview_puts_the_most_used_sport_first(runtime) -> None:
    from datetime import UTC, datetime

    from vibesynergy.store.schema import activity_unified

    def done(key: str, sport: str, seconds: float, day: date = TODAY) -> dict:
        return {
            "group_id": key,
            "subject_id": 1,
            "start_utc": datetime(day.year, day.month, day.day, 8, tzinfo=UTC),
            "local_date": day,
            "sport": sport,
            "moving_s": seconds,
            "primary_source": "files",
            "sources": [f"files:{key}"],
            "updated_at": datetime(2026, 1, 1, tzinfo=UTC),
        }

    with runtime.engine.begin() as conn:
        conn.execute(
            activity_unified.insert(),
            [
                done("r1", "running", 3600),
                done("r2", "trail_running", 3600),
                done("b1", "cycling", 5400),
                done("s1", "lap_swimming", 99999, TODAY - timedelta(days=500)),  # too long ago
            ],
        )
    data = thresholds.overview(runtime.engine, today=TODAY)
    assert [s["sport"] for s in data["sports"]] == ["run", "bike", "swim"]
    assert [s["volume_s"] for s in data["sports"]] == [7200.0, 5400.0, 0.0]


# Edits, proposals, history --------------------------------------------------------------------


def test_edit_saves_at_once_and_keeps_history(runtime) -> None:
    client = _client(runtime)
    first = client.post(
        "/api/thresholds/set",
        json={"sport": "bike", "metric": "ftp", "value": 300, "date_set": "2026-03-01"},
        headers=WRITE,
    )
    assert first.status_code == 200
    reply = client.post(
        "/api/thresholds/set",
        json={"sport": "bike", "metric": "ftp", "value": 310, "method": "test"},
        headers=WRITE,
    )
    assert reply.status_code == 200
    bike = reply.json()["data"]["sports"][0]
    ftp = bike["metrics"][0]
    assert ftp["plan"]["value"] == 310 and ftp["plan"]["method"] == "test"
    assert [(h["value"], h["previous"], h["status"]) for h in ftp["history"]][:2] == [
        (310, 300, "current"),
        (300, None, "superseded"),
    ]
    assert reply.json()["data"]["push_results"] == []
    assert (
        coach_workouts.workout_generation_thresholds(runtime.engine)["bike"]["ftp"]["value"] == 310
    )
    wrong = client.post(
        "/api/thresholds/set", json={"sport": "bike", "metric": "ftp", "value": 5}, headers=WRITE
    )
    assert wrong.status_code == 400


def test_coach_proposal_with_activity_then_take_over(runtime) -> None:
    row = coach_workouts.propose_threshold_change(
        runtime.engine,
        sport="bike",
        metric="ftp",
        value=305,
        unit="W",
        summary="FTP-test: 20 min op 320 W.",
        idempotency_key="ftp-test-1",
        method="test",
        activity_id="group-ftp-test",
        date_set=date(2026, 3, 5),
    )
    assert row["meta"]["activity_id"] == "group-ftp-test"
    assert coach_workouts.workout_generation_thresholds(runtime.engine) == {}
    client = _client(runtime)
    data = client.get("/api/thresholds").json()["data"]
    proposal = data["proposals"][0]
    assert proposal["activity_id"] == "group-ftp-test"
    assert proposal["summary"].startswith("FTP-test")
    assert proposal["date_set"] == "2026-03-05"
    taken = client.post(f"/api/thresholds/{proposal['id']}/accept", json={}, headers=WRITE)
    assert taken.status_code == 200
    assert taken.json()["data"]["proposals"] == []
    current = coach_workouts.workout_generation_thresholds(runtime.engine)["bike"]["ftp"]
    assert current["value"] == 305 and current["method"] == "test"
    feed = coach_workouts.pending_workout_regeneration(runtime.engine)["pending_regeneration"]
    assert feed and feed[0]["metric"] == "ftp"
    history = taken.json()["data"]["sports"][0]["metrics"][0]["history"]
    assert history[0]["activity_id"] == "group-ftp-test"


def test_dismissed_proposal_stays_out_of_the_plan(runtime) -> None:
    row = coach_workouts.propose_threshold_change(
        runtime.engine,
        sport="run",
        metric="lthr",
        value=175,
        unit="bpm",
        summary="Race suggests a higher LTHR.",
        idempotency_key="lthr-race-1",
        method="race",
    )
    threshold_id = row["meta"]["athlete_threshold_id"]
    reply = _client(runtime).post(f"/api/thresholds/{threshold_id}/dismiss", headers=WRITE)
    assert reply.status_code == 200
    assert reply.json()["data"]["proposals"] == []
    assert coach_workouts.workout_generation_thresholds(runtime.engine) == {}
    again = _client(runtime).post(f"/api/thresholds/{threshold_id}/accept", headers=WRITE)
    assert again.status_code == 400


def test_old_swim_threshold_pace_proposal_becomes_css(runtime) -> None:
    row = coach_workouts.propose_threshold_change(
        runtime.engine,
        sport="swim",
        metric="threshold_pace",
        value=150,
        unit="s/100m",
        summary="Voorlopige CSS 2:30/100 m.",
        idempotency_key="swim-css-1",
    )
    thresholds.accept(runtime.engine, row["meta"]["athlete_threshold_id"])
    swim = thresholds.current_values(runtime.engine)["swim"]
    assert swim["css"]["value"] == 150 and swim["css"]["unit"] == "s/100m"
    assert "threshold_pace" not in swim


def test_mcp_propose_and_read(runtime) -> None:
    async def go():
        tokens = set_connection("user", "user")
        try:
            async with Client(build_server(runtime)) as client:
                proposed = await client.call_tool(
                    "vibesynergy_coach_threshold_propose",
                    {
                        "sport": "run",
                        "metric": "threshold_pace",
                        "value": 3.03,
                        "unit": "m/s",
                        "summary": "10 km-wedstrijd: drempeltempo 5:30/km.",
                        "idempotency_key": "run-pace-race",
                        "method": "race",
                        "date_set": "2026-11-02",
                    },
                )
                read = await client.call_tool("vibesynergy_thresholds", {})
                return proposed, read
        finally:
            reset_connection(tokens)

    proposed, read = anyio.run(go)
    assert not proposed.is_error, proposed.content
    entry = proposed.structured_content or json.loads(proposed.content[0].text)
    stamp = entry["data"]["meta"]["harness"]  # an entry, so stamped like any other (#386)
    assert stamp["via"] == "mcp" and stamp["role"] and stamp["task"] is None
    data = read.structured_content or json.loads(read.content[0].text)
    data = data["data"]
    assert data["proposals"][0]["value"] == 330.0
    assert data["proposals"][0]["method"] == "race"
    assert data["sports"]["run"]["values"] == {}  # not in the plan until taken over


# Pushes ---------------------------------------------------------------------------------------


class FakeIcu:
    def __init__(self, settings, *, keep=False):
        self.settings = settings
        self.keep = keep
        self.sent: list[tuple] = []

    def sport_settings(self):
        return json.loads(json.dumps(self.settings))

    def update_sport_settings(self, settings_id, fields):
        self.sent.append((settings_id, dict(fields)))
        if not self.keep:
            for item in self.settings:
                if item["id"] == settings_id:
                    item.update(fields)


def _bike_plan(runtime) -> None:
    for metric, value in (("ftp", 300), ("lthr", 140), ("max_hr", 190)):
        thresholds.set_value(runtime.engine, sport="bike", metric=metric, value=value, today=TODAY)


def _audit(runtime) -> list[dict]:
    with runtime.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(audit_log.c.action, audit_log.c.outcome, audit_log.c.detail).where(
                    audit_log.c.action.like("threshold.push.%")
                )
            ).mappings()
        ]


def test_push_to_intervals_sends_the_plan_and_reads_back(runtime) -> None:
    _bike_plan(runtime)
    fake = FakeIcu(_icu_settings(ftp=250, lthr=155, hr_zones=[120, 130, 140, 150, 155, 160, 180]))
    result = threshold_push.push_intervals(runtime, "bike", client_factory=lambda: fake)
    assert result["ok"] is True, result
    assert fake.sent == [
        (
            11,
            {
                "lthr": 140,
                "max_hr": 190,
                "hr_zones": [113, 124, 130, 138, 142, 148, 190],
                "ftp": 300,
            },
        )
    ]
    assert result["before"]["ftp"] == 250
    audit = _audit(runtime)
    assert audit[-1]["action"] == "threshold.push.intervals" and audit[-1]["outcome"] == "ok"
    assert audit[-1]["detail"]["sent"]["ftp"] == 300


def test_push_to_intervals_reports_a_value_it_did_not_take(runtime) -> None:
    _bike_plan(runtime)
    fake = FakeIcu(_icu_settings(ftp=250), keep=True)
    result = threshold_push.push_intervals(runtime, "bike", client_factory=lambda: fake)
    assert result["ok"] is False and result["error"] == "not_applied"
    assert "ftp" in result["not_applied"]
    assert _audit(runtime)[-1]["outcome"] == "failed"


def test_swim_css_goes_to_intervals_as_speed(runtime) -> None:
    thresholds.set_value(runtime.engine, sport="swim", metric="css", value=150, today=TODAY)
    fake = FakeIcu(_icu_settings())
    fake.settings[2]["threshold_pace"] = 0.5
    result = threshold_push.push_intervals(runtime, "swim", client_factory=lambda: fake)
    assert result["ok"] is True
    assert fake.sent == [(13, {"threshold_pace": 0.6667})]


class FakeResponse:
    def json(self):
        return {}


class FakeGarminHttp:
    def __init__(self, api, keep_ftp=False):
        self.api = api
        self.keep_ftp = keep_ftp
        self.puts: list[tuple[str, list]] = []

    def put(self, domain, path, json):
        self.puts.append((path, json))
        if path.endswith("heartRateZones"):
            self.api.hr = json
        elif not self.keep_ftp:  # like Garmin: only the sports sent change
            sent = {row["sport"]: row for row in json}
            self.api.power = [{**row, **sent.get(row["sport"], {})} for row in self.api.power]
        return FakeResponse()


class FakeGarmin:
    def __init__(self, keep_ftp=False):
        self.hr = [
            {"sport": "DEFAULT", "lactateThresholdHeartRateUsed": 165, "maxHeartRateUsed": 188},
            {
                "sport": "CYCLING",
                "lactateThresholdHeartRateUsed": 145,
                "maxHeartRateUsed": 188,
                "zone1Floor": 100,
                "zone2Floor": 120,
                "zone3Floor": 130,
                "zone4Floor": 140,
                "zone5Floor": 150,
                "changeState": "UNCHANGED",
            },
        ]
        self.power = [
            {"sport": "CYCLING", "functionalThresholdPower": 290.0, "zone1Floor": 0.0},
            {"sport": "RUNNING", "functionalThresholdPower": 400.0, "zone1Floor": 250.0},
        ]
        self.client = FakeGarminHttp(self, keep_ftp)

    def get_heart_rate_zones(self):
        return json.loads(json.dumps(self.hr))

    def get_power_zones(self):
        return json.loads(json.dumps(self.power))


def test_push_to_garmin_sets_hr_profile_and_ftp(runtime) -> None:
    _bike_plan(runtime)
    fake = FakeGarmin()
    result = threshold_push.push_garmin(runtime, "bike", api_factory=lambda: fake)
    assert result["ok"] is True, result
    hr_put = dict(fake.client.puts[0][1][1])
    assert hr_put["lactateThresholdHeartRateUsed"] == 140
    assert hr_put["maxHeartRateUsed"] == 190
    assert [hr_put[f"zone{n}Floor"] for n in (2, 3, 4, 5)] == [114, 125, 131, 139]
    assert fake.client.puts[0][1][0]["lactateThresholdHeartRateUsed"] == 165  # DEFAULT kept
    power_put = fake.client.puts[1]
    assert power_put[0].endswith("powerZones/all")
    assert [row["sport"] for row in power_put[1]] == ["CYCLING"]  # only the one sport
    assert power_put[1][0]["functionalThresholdPower"] == 300
    assert "userLocalTime" not in power_put[1][0]
    assert _audit(runtime)[-1]["action"] == "threshold.push.garmin"


def test_garmin_keeping_its_own_ftp_is_reported(runtime) -> None:
    _bike_plan(runtime)
    result = threshold_push.push_garmin(runtime, "bike", api_factory=lambda: FakeGarmin(True))
    assert result["ok"] is False and result["error"] == "not_applied"
    assert result["not_applied"] == ["ftp"]


def test_garmin_not_connected(runtime) -> None:
    _bike_plan(runtime)

    def no_login():
        raise RuntimeError("not logged in")

    result = threshold_push.push_garmin(runtime, "bike", api_factory=no_login)
    assert result["error"] == "not_connected"


class FakeSwimGarmin:
    """Garmin's critical swim speed history: latest/{date} and a POST that adds one."""

    def __init__(self, speed=1000, keep=False):
        self.css = {
            "version": 1703397999852,
            "criticalSwimSpeed": speed,
            "measurementTimestampLocal": "2023-12-24T07:00:23.0",
            "measurementTimestampGMT": "2023-12-24T06:00:23.0",
            "biometricSourceType": "CHANGE_LOG",
        }
        self.keep = keep
        self.posts: list = []
        self.client = self

    def connectapi(self, path):
        assert path.startswith("/biometric-service/criticalSwimSpeed/latest/")
        return dict(self.css)

    def post(self, domain, path, json):
        assert domain == "connectapi" and path == "/biometric-service/criticalSwimSpeed"
        self.posts.append(json)
        if not self.keep:
            self.css = {**json, "version": 1793000000000}
        return FakeResponse()


def _swim_css(runtime, seconds=150) -> None:
    thresholds.set_value(runtime.engine, sport="swim", metric="css", value=seconds, today=TODAY)


def test_push_css_to_garmin_saves_a_manual_measurement(runtime) -> None:
    _swim_css(runtime, 150)  # 2:30 /100 m
    fake = FakeSwimGarmin()
    result = threshold_push.push_garmin(runtime, "swim", api_factory=lambda: fake)
    assert result["ok"] is True, result
    assert result["skipped"] == []
    (body,) = fake.posts
    assert body["criticalSwimSpeed"] == 667 and body["version"] == 0
    assert body["biometricSourceType"] == "MANUAL"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{2,3}", body["measurementTimestampGMT"])
    assert re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{2,3}", body["measurementTimestampLocal"]
    )
    assert result["before"]["css"]["mm_per_s"] == 1000
    assert result["after"]["css"]["mm_per_s"] == 667
    audit = _audit(runtime)[-1]
    assert audit["action"] == "threshold.push.garmin" and audit["outcome"] == "ok"


def test_push_css_already_in_garmin_adds_nothing(runtime) -> None:
    _swim_css(runtime, 100)  # 1:40 /100 m = 1000 mm/s
    fake = FakeSwimGarmin(1000)
    result = threshold_push.push_garmin(runtime, "swim", api_factory=lambda: fake)
    assert result["ok"] is True and fake.posts == []


def test_garmin_keeping_its_own_css_is_reported(runtime) -> None:
    _swim_css(runtime, 150)
    fake = FakeSwimGarmin(keep=True)
    result = threshold_push.push_garmin(runtime, "swim", api_factory=lambda: fake)
    assert result["error"] == "not_applied" and result["not_applied"] == ["css"]
    assert _audit(runtime)[-1]["outcome"] == "failed"


def test_css_outside_what_garmin_accepts_is_refused() -> None:
    from vibesynergy.sources.garmin import swim_speed

    now = utc_now()
    assert swim_speed.body(333, now, "Europe/Amsterdam")["criticalSwimSpeed"] == 333
    assert swim_speed.body(2000, now, "Europe/Amsterdam")["criticalSwimSpeed"] == 2000
    for bad in (332, 2001):
        with pytest.raises(ValueError):
            swim_speed.body(bad, now, "Europe/Amsterdam")
    assert swim_speed.mm_per_s(150) == 667 and swim_speed.seconds_per_100m(1000) == 100.0


def test_css_timestamp_keeps_two_millisecond_digits() -> None:
    from datetime import UTC, datetime

    from vibesynergy.sources.garmin import swim_speed

    moment = datetime(2026, 11, 1, 9, 5, 3, 7000, tzinfo=UTC)
    body = swim_speed.body(667, moment, "Europe/Amsterdam")
    assert body["measurementTimestampGMT"] == "2026-11-01T09:05:03.07"
    assert body["measurementTimestampLocal"] == "2026-11-01T10:05:03.07"


def test_garmin_css_shows_as_platform_value_and_mismatch(runtime) -> None:
    _swim_css(runtime, 150)
    _garmin_zone(runtime, "css", "swimming", [], 1000)
    data = thresholds.overview(runtime.engine, today=TODAY, icu_settings=lambda: [])
    swim = next(s for s in data["sports"] if s["sport"] == "swim")
    css = next(m for m in swim["metrics"] if m["metric"] == "css")
    assert css["garmin"] == 100.0
    assert {
        "platform": "garmin",
        "metric": "css",
        "platform_value": 100.0,
        "plan_value": 150.0,
    } in swim["mismatches"]


def test_portal_pushes_only_what_is_ticked(runtime, monkeypatch) -> None:
    calls: list[tuple] = []
    monkeypatch.setattr(
        threshold_push,
        "push_garmin",
        lambda rt, sport: calls.append(("garmin", sport)) or {"platform": "garmin", "ok": True},
    )
    monkeypatch.setattr(
        threshold_push,
        "push_intervals",
        lambda rt, sport: (
            calls.append(("intervals", sport)) or {"platform": "intervals", "ok": True}
        ),
    )
    client = _client(runtime)
    client.post(
        "/api/thresholds/set",
        json={"sport": "run", "metric": "lthr", "value": 170},
        headers=WRITE,
    )
    assert calls == []
    reply = client.post(
        "/api/thresholds/set",
        json={"sport": "run", "metric": "max_hr", "value": 190, "push": {"intervals": True}},
        headers=WRITE,
    )
    assert calls == [("intervals", "run")]
    assert reply.json()["data"]["push_results"] == [{"platform": "intervals", "ok": True}]
    # A coach proposal never pushes by itself, not even when it is taken over.
    row = coach_workouts.propose_threshold_change(
        runtime.engine,
        sport="run",
        metric="lthr",
        value=172,
        unit="bpm",
        summary="x",
        idempotency_key="no-push",
    )
    client.post(f"/api/thresholds/{row['meta']['athlete_threshold_id']}/accept", headers=WRITE)
    assert calls == [("intervals", "run")]


def test_intervals_client_writes_only_sport_settings_fields() -> None:
    seen: list = []

    def exchange(method, url, params, headers, body):
        seen.append((method, url, dict(params), json.loads(body) if body else None))
        return 200, {}, b"{}"

    client = IntervalsIcuClient("key", "i123", exchange=exchange, write_interval=0, interval=0)
    client.update_sport_settings(11, {"ftp": 300})
    assert seen == [
        (
            "PUT",
            "https://intervals.icu/api/v1/athlete/i123/sport-settings/11",
            {"recalcHrZones": "false"},
            {"ftp": 300},
        )
    ]
    with pytest.raises(IntervalsIcuError):
        client.update_sport_settings(11, {"w_prime": 20000})


class FakeRunGarmin:
    """Garmin for a run push: HR profiles incl. DEFAULT, and the profile's user settings."""

    def __init__(self, auto=True, keep_pace=False):
        self.keep_pace = keep_pace
        self.hr = [
            {
                "sport": "DEFAULT",
                "lactateThresholdHeartRateUsed": 165,
                "maxHeartRateUsed": 188,
                "trainingMethod": "LACTATE_THRESHOLD",
                "zone1Floor": 110,
                "zone2Floor": 125,
                "zone3Floor": 140,
                "zone4Floor": 155,
                "zone5Floor": 170,
            },
            {
                "sport": "RUNNING",
                "lactateThresholdHeartRateUsed": 168,
                "maxHeartRateUsed": 190,
                "trainingMethod": "LACTATE_THRESHOLD",
                "zone1Floor": 105,
                "zone2Floor": 140,
                "zone3Floor": 150,
                "zone4Floor": 160,
                "zone5Floor": 168,
            },
        ]
        self.user = {
            "lactateThresholdHeartRate": 167,
            "lactateThresholdSpeed": 0.3125,  # 5:20 /km
            "thresholdHeartRateAutoDetected": auto,
            "ftpAutoDetected": auto,
        }
        api = self

        class Http:
            def put(self, domain, path, json):
                if path.endswith("heartRateZones"):
                    api.hr = json
                else:
                    data = dict(json["userData"])
                    if api.keep_pace:
                        data.pop("lactateThresholdSpeed", None)
                    api.user.update(data)
                return FakeResponse()

            def connectapi(self, path):
                return {"userData": dict(api.user)}

        self.client = Http()
        self.profile_id = 1234567
        self.display_name = "athlete"

    def get_heart_rate_zones(self):
        return json.loads(json.dumps(self.hr))

    def get_power_zones(self):
        return []

    # What the profile snapshot (sync dataset "profile") reads.
    def get_user_profile(self):
        return {"userData": dict(self.user)}

    def get_userprofile_settings(self):
        return {}

    def get_full_name(self):
        return "Athlete"

    def get_unit_system(self):
        return "metric"


def test_run_push_writes_running_default_and_the_profile_lactate_threshold(runtime) -> None:
    """DEFAULT = RUNNING, the profile LT (HR and pace) and auto-detection off."""
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=170, today=TODAY)
    thresholds.set_value(runtime.engine, sport="run", metric="max_hr", value=190, today=TODAY)
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=300, today=TODAY
    )
    fake = FakeRunGarmin()
    result = threshold_push.push_garmin(runtime, "run", api_factory=lambda: fake)
    assert result["ok"] is True, result
    run = next(z for z in fake.hr if z["sport"] == "RUNNING")
    default = next(z for z in fake.hr if z["sport"] == "DEFAULT")
    keys = ["lactateThresholdHeartRateUsed", "maxHeartRateUsed"] + [
        f"zone{n}Floor" for n in range(1, 6)
    ]
    assert run["lactateThresholdHeartRateUsed"] == 170
    assert {k: default[k] for k in keys} == {k: run[k] for k in keys}
    assert fake.user["lactateThresholdHeartRate"] == 170
    assert fake.user["lactateThresholdSpeed"] == 0.33333  # 12.0 km/h: m/s / 10 (#320)
    assert fake.user["thresholdHeartRateAutoDetected"] is False
    assert result["after"]["lactate"] == {"lthr": 170, "pace_s_per_km": 300.0, "auto_detect": False}


def test_garmin_general_profile_unlike_running_is_a_mismatch(runtime) -> None:
    """Garmin's DEFAULT heart-rate profile must equal RUNNING."""
    _garmin_zone(runtime, "hr", "running", [105, 140, 150, 160, 170, 190], 170, 190)
    _garmin_zone(runtime, "hr", "default", [110, 125, 140, 155, 170, 188], 165, 188)
    run = thresholds.garmin_values(runtime.engine)["run"]
    assert run["default_hr"] == {"lthr": 165, "max_hr": 188, "hr_floors": [125, 140, 155, 170]}
    found = thresholds.mismatches("run", {}, {}, {"garmin": run})
    assert [m["metric"] for m in found] == ["hr_default"]


def test_garmin_profile_lactate_threshold_and_auto_detect_are_compared(runtime) -> None:
    """the profile LT and auto-detection come from the Garmin profile snapshot."""
    from vibesynergy.sources.garmin import mappers

    stored = runtime.raw.put(
        source="garmin",
        dataset="profile",
        item_key="snapshot",
        payload=json.dumps(
            {
                "user_profile": {
                    "userData": {
                        "lactateThresholdHeartRate": 167,
                        "lactateThresholdSpeed": 0.3125,
                        "thresholdHeartRateAutoDetected": True,
                    }
                }
            }
        ).encode(),
        content_type="application/json",
    )
    raw = runtime.raw.load(stored.id)
    (zone,) = list(mappers.map_profile_threshold(raw, "Europe/Amsterdam"))
    assert (zone.kind, zone.sport, zone.threshold) == ("lt", "running", 167)
    assert zone.extra["pace_s_per_km"] == 320.0 and zone.extra["auto_detect"] is True
    garmin = {"profile_lt": {"lthr": 167, "pace_s_per_km": 320.0, "auto_detect": True}}
    found = thresholds.mismatches(
        "run", {"lthr": 170, "threshold_pace": 300}, {}, {"garmin": garmin}
    )
    assert [m["metric"] for m in found] == ["profile_lthr", "profile_pace", "auto_detect"]


def _run_plan(runtime, pace=300) -> None:
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=170, today=TODAY)
    thresholds.set_value(runtime.engine, sport="run", metric="max_hr", value=190, today=TODAY)
    thresholds.set_value(
        runtime.engine, sport="run", metric="threshold_pace", value=pace, today=TODAY
    )


def _run_card(runtime) -> dict:
    data = thresholds.overview(runtime.engine, today=TODAY, icu_settings=lambda: [])
    return next(s for s in data["sports"] if s["sport"] == "run")


def test_a_successful_push_stores_what_garmin_holds_now(runtime) -> None:
    """#320: the comparison right after "Garmin: done" uses the push's own read-back, not
    the last synced snapshot, so it shows no difference."""
    _run_plan(runtime)
    # An old snapshot from before the push: Garmin's values of days ago.
    _garmin_zone(runtime, "hr", "running", [105, 140, 150, 160, 168, 190], 168, 190)
    assert _run_card(runtime)["mismatches"]
    fake = FakeRunGarmin()
    result = threshold_push.push_garmin(runtime, "run", api_factory=lambda: fake)
    assert result["ok"] is True, result
    assert result["refreshed"] == ["heart_rate_zones", "profile"]
    run = _run_card(runtime)
    assert run["mismatches"] == []
    garmin = thresholds.garmin_values(runtime.engine)["run"]
    assert garmin["lthr"] == 170
    assert garmin["profile_lt"] == {"lthr": 170, "pace_s_per_km": 300.0, "auto_detect": False}


def test_a_part_garmin_kept_is_the_only_difference_named(runtime) -> None:
    _run_plan(runtime)
    fake = FakeRunGarmin(keep_pace=True)
    result = threshold_push.push_garmin(runtime, "run", api_factory=lambda: fake)
    assert result["error"] == "not_applied" and result["not_applied"] == ["lactate_pace"]
    assert [
        (m["metric"], m["platform_value"], m["plan_value"])
        for m in _run_card(runtime)["mismatches"]
    ] == [("profile_pace", 320.0, 300)]


def test_a_profile_written_with_the_old_unit_shows_as_a_pace_difference(runtime) -> None:
    """Before #320 a plan pace of 5:00 /km was written as 0.300; read right, that is
    5:33 /km, so the page asks to set the plan in Garmin again."""
    _run_plan(runtime)
    stored = runtime.raw.put(
        source="garmin",
        dataset="profile",
        item_key="current",
        payload=json.dumps(
            {
                "user_profile": {
                    "userData": {
                        "lactateThresholdHeartRate": 170,
                        "lactateThresholdSpeed": 0.3,
                        "thresholdHeartRateAutoDetected": False,
                    }
                }
            }
        ).encode(),
        content_type="application/json",
    )
    runtime.normaliser.normalise(stored.id)
    found = [m for m in _run_card(runtime)["mismatches"] if m["platform"] == "garmin"]
    assert found == [
        {"platform": "garmin", "metric": "profile_pace", "platform_value": 333.3, "plan_value": 300}
    ]


def test_a_bike_push_refreshes_the_zone_snapshots(runtime) -> None:
    _bike_plan(runtime)
    result = threshold_push.push_garmin(runtime, "bike", api_factory=FakeGarmin)
    assert result["ok"] is True
    assert result["refreshed"] == ["heart_rate_zones", "power_zones"]
    bike = thresholds.garmin_values(runtime.engine)["bike"]
    assert (bike["lthr"], bike["ftp"]) == (140, 300)


def test_a_failing_snapshot_read_keeps_the_push_result(runtime) -> None:
    """A snapshot read that fails leaves the last snapshot; the push's own check stands."""

    class NoProfile(FakeRunGarmin):
        def get_user_profile(self):
            raise RuntimeError("profile read failed")

    _run_plan(runtime)
    result = threshold_push.push_garmin(runtime, "run", api_factory=NoProfile)
    assert result["ok"] is True
    assert result["refreshed"] == ["heart_rate_zones"]


# Derived values and undo (#463) -------------------------------------------------------------


def _hr_sessions(runtime, peaks: list[int], sport: str = "running") -> None:
    from datetime import UTC, datetime

    from vibesynergy.store.schema import activity_unified

    now = utc_now()
    with runtime.engine.begin() as conn:
        for index, peak in enumerate(peaks):
            day = TODAY - timedelta(days=10 + index * 7)
            conn.execute(
                activity_unified.insert().values(
                    group_id=f"synthetic-{sport}-{index}",
                    subject_id=1,
                    start_utc=datetime(day.year, day.month, day.day, 7, tzinfo=UTC),
                    local_date=day,
                    sport=sport,
                    max_hr=peak,
                    primary_source="garmin",
                    sources=[f"garmin:{sport}{index}"],
                    updated_at=now,
                )
            )


def test_a_max_heart_rate_is_derived_only_from_enough_sessions_and_only_upwards(runtime) -> None:
    def run(plan=None):
        return next(
            s
            for s in thresholds.overview(runtime.engine, today=TODAY)["sports"]
            if s["sport"] == "run"
        )

    assert run()["derived"] == []  # a sport without heart-rate sessions says nothing
    # A threshold far below the peaks: the peaks can be a maximum.
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=165, today=TODAY)
    # Two sessions are too little to say anything: the page is told so, with the count.
    _hr_sessions(runtime, [188, 181])
    assert run()["derived"] == [{"metric": "max_hr", "value": None, "sessions": 2}]
    # Three sessions: the highest peak is offered, with the session it came from.
    _hr_sessions(runtime, [176], sport="trail_running")
    found = run()["derived"][0]
    assert found["value"] == 188 and found["sessions"] == 3
    assert found["activity_id"] == "synthetic-running-0" and found["date"]
    # A plan value close to the peak (within 2 bpm) or higher offers nothing: a peak is only a
    # lower bound, so it never suggests lowering the maximum.
    thresholds.set_value(runtime.engine, sport="run", metric="max_hr", value=187, today=TODAY)
    assert run()["derived"] == []
    thresholds.set_value(runtime.engine, sport="run", metric="max_hr", value=195, today=TODAY)
    assert run()["derived"] == []
    thresholds.set_value(runtime.engine, sport="run", metric="max_hr", value=180, today=TODAY)
    assert run()["derived"][0]["value"] == 188


def test_about_you_shows_what_the_data_shows_or_nothing(runtime) -> None:
    assert thresholds.about_you(runtime.engine, TODAY) == {"max_hr": None, "resting_hr": None}
    thresholds.set_value(runtime.engine, sport="run", metric="lthr", value=165, today=TODAY)
    _hr_sessions(runtime, [185, 179, 190])
    _hr_sessions(runtime, [192], sport="cycling")
    # A lone summary maximum that no other session of that sport backs up is not trusted (#695).
    assert thresholds.about_you(runtime.engine, TODAY)["max_hr"]["value"] == 190
    _hr_sessions(runtime, [192, 187], sport="trail_running")
    about = thresholds.about_you(runtime.engine, TODAY)
    assert about["max_hr"]["value"] == 192 and about["resting_hr"] is None


def test_using_a_derived_value_can_be_undone_and_the_old_value_returns(runtime) -> None:
    _hr_sessions(runtime, [188, 181, 176])
    client = _client(runtime)
    client.post(
        "/api/thresholds/set",
        json={"sport": "run", "metric": "max_hr", "value": 180, "date_set": "2026-03-01"},
        headers=WRITE,
    )
    used = client.post(
        "/api/thresholds/set",
        json={
            "sport": "run",
            "metric": "max_hr",
            "value": 188,
            "method": "field",
            "activity_id": "synthetic-running-0",
        },
        headers=WRITE,
    ).json()["data"]
    run = next(s for s in used["sports"] if s["sport"] == "run")
    max_hr = next(m for m in run["metrics"] if m["metric"] == "max_hr")
    assert max_hr["plan"]["value"] == 188 and run["derived"] == []
    undone = client.post(f"/api/thresholds/{max_hr['plan']['id']}/undo", headers=WRITE)
    assert undone.status_code == 200
    run = next(s for s in undone.json()["data"]["sports"] if s["sport"] == "run")
    max_hr = next(m for m in run["metrics"] if m["metric"] == "max_hr")
    assert max_hr["plan"]["value"] == 180  # what it replaced is in use again
    assert [h["status"] for h in max_hr["history"]][:2] == ["dismissed", "current"]
    # Only the value in use can be undone; unknown rows are not found.
    undone_id = next(h["id"] for h in max_hr["history"] if h["status"] == "dismissed")
    assert client.post(f"/api/thresholds/{undone_id}/undo", headers=WRITE).status_code == 400
    assert client.post("/api/thresholds/99999/undo", headers=WRITE).status_code == 404


def test_undoing_the_first_value_leaves_none(runtime) -> None:
    client = _client(runtime)
    row = client.post(
        "/api/thresholds/set",
        json={"sport": "bike", "metric": "ftp", "value": 250},
        headers=WRITE,
    ).json()["data"]["sports"][0]["metrics"][0]["plan"]
    undone = client.post(f"/api/thresholds/{row['id']}/undo", headers=WRITE).json()["data"]
    bike = next(s for s in undone["sports"] if s["sport"] == "bike")
    assert next(m for m in bike["metrics"] if m["metric"] == "ftp")["plan"] is None
    assert client.post(f"/api/thresholds/{row['id']}/undo", headers=WRITE).status_code == 400


def test_zone_2_starts_exactly_at_friel_percentage_of_lthr() -> None:
    # Run: 85% of 160 is exactly 136, so 135 is zone 1, 136 is the start of zone 2.
    run = thresholds.hr_zones("run", 160, 190)
    assert run[0]["high"] == 135
    assert run[1]["low"] == 136
    # Bike: 81% of 160 is 129.6, which rounds up: 129 in zone 1, 130 the start of zone 2.
    bike = thresholds.hr_zones("bike", 160, 190)
    assert (bike[0]["high"], bike[1]["low"]) == (129, 130)
    # Exact percentages that float arithmetic might undershoot (0.99 * 100 and the like).
    for lthr in range(80, 221):
        for sport in ("run", "bike"):
            zones = thresholds.hr_zones(sport, lthr, 300)
            for lower, upper in itertools.pairwise(zones):
                assert upper["low"] == lower["high"] + 1
                assert lower["low"] is None or lower["low"] <= lower["high"]


def test_every_zone_boundary_at_minus_one_exact_and_plus_one_bpm() -> None:
    from vibesynergy.query import own_load, zone_times

    inputs = own_load.Inputs(
        ftp=None,
        css=None,
        threshold_pace=None,
        lthr={"run": 160.0},
        max_hr={"run": 190.0},
        rest_hr=50.0,
    )
    floors = zone_times.bounds("hr", "run", inputs)
    zones = thresholds.hr_zones("run", 160, 190)
    assert floors == [0.0, 136.0, 143.0, 151.0, 159.0]  # starts of Z1, Z2, Z3, Z4, Z5
    for start, zone in zip(floors[1:], (2, 3, 4, 5), strict=True):
        assert zones[zone - 1]["low"] == start
        for bpm, expected in ((start - 1, zone - 1), (start, zone), (start + 1, zone)):
            assert zone_times.seconds_by_zone([0.0, 1.0], [bpm, bpm], floors) == {expected: 1.0}


def test_zones_never_invert_when_max_hr_is_low() -> None:
    zones = thresholds.hr_zones("run", 170, 175)
    lows = [z["low"] for z in zones]
    highs = [z["high"] for z in zones]
    assert all(low <= high for low, high in zip(lows[1:], highs[1:], strict=True))
    assert highs == sorted(highs) and lows[1:] == sorted(lows[1:])
    assert zones[-1]["high"] == 175 and zones[-1].get("empty")
    assert not zones[0].get("empty")
    assert thresholds.hr_upper_bounds(zones) == highs
    assert thresholds.garmin_hr_floors(zones) == lows[1:5]
