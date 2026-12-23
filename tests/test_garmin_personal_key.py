"""The athlete's own Garmin key (#907): checked, encrypted, never returned; the trial."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import requests
from fastapi.testclient import TestClient

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime
from vibesynergy.sources.garmin import personal

KEY = "garmin-personal-secret-0123456789"
TOKEN = "eyJhead.eyJbody.signature"
TODAY = date(2030, 6, 15)
ENDS = date(2031, 6, 14)
HOST = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{HOST}:8447"}


class Reply:
    def __init__(self, code: int = 200, body=None, content: bytes | None = None) -> None:
        self.status_code = code
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content = content if content is not None else self.text.encode()

    def json(self):
        return json.loads(self.text)


@pytest.fixture
def garmin(monkeypatch):
    """A fake Garmin: ``answers`` maps a part of the path to a reply (or a function)."""

    fake = SimpleNamespace(token=Reply(200, TOKEN), answers={}, calls=[])

    def post(url, headers, **kwargs):
        assert url == personal.BASE + personal.TOKEN_PATH
        assert kwargs["allow_redirects"] is False
        assert headers["Authorization"] == f"ApiKey {KEY}"
        return fake.token

    def get(url, headers, **kwargs):
        assert url.startswith(personal.BASE + "/") and kwargs["allow_redirects"] is False
        assert headers["Authorization"] == f"Bearer {TOKEN}" and KEY not in url
        fake.calls.append(url)
        for part, answer in fake.answers.items():
            if part in url:
                return answer(url) if callable(answer) else answer
        return Reply(404, {})

    monkeypatch.setattr(personal.requests, "post", post)
    monkeypatch.setattr(personal.requests, "get", get)
    return fake


def run(settings) -> dict:
    started = "2030-06-15T10:00:00+00:00"
    personal._store(settings.secrets_dir).set(
        personal.TRIAL, {"state": "running", "started": started, "results": {}, "reason": None}
    )
    personal.run_trial(settings.secrets_dir, TODAY, started, pause=lambda _seconds: None)
    return personal._store(settings.secrets_dir).get(personal.TRIAL)


def test_key_is_checked_and_encrypted(settings, garmin) -> None:
    assert personal.status(settings.secrets_dir, TODAY)["set"] is False
    found = personal.save(settings.secrets_dir, f" {KEY}\n", ENDS, TODAY)
    assert found == {"set": True, "expires": "2031-06-14", "days_left": 364, "trial": None}
    folder = settings.secrets_dir / personal.STORE
    assert [p.name for p in folder.glob("key.*") if p.suffix != ".lock"] == ["key.enc"]
    assert KEY.encode() not in (folder / "key.enc").read_bytes()
    personal.clear(settings.secrets_dir)
    assert personal.status(settings.secrets_dir, TODAY)["set"] is False


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (Reply(401, ""), "does not accept"),
        (Reply(200, "<html>sign in</html>"), "does not accept"),
        (Reply(302, ""), "does not accept"),
        (Reply(429, ""), "slow down"),
        (Reply(503, ""), "could not be reached"),
    ],
)
def test_a_refused_key_leaves_the_stored_one(settings, garmin, reply, message) -> None:
    personal.save(settings.secrets_dir, KEY, ENDS, TODAY)
    garmin.token = reply
    with pytest.raises(ValueError, match=message) as error:
        personal.save(settings.secrets_dir, KEY, ENDS - timedelta(days=30), TODAY)
    assert KEY not in str(error.value)
    assert personal.status(settings.secrets_dir, TODAY)["expires"] == "2031-06-14"


def test_wrong_input_never_reaches_garmin(settings, monkeypatch) -> None:
    monkeypatch.setattr(personal.requests, "post", lambda *a, **k: pytest.fail("called"))
    for key in ("", "short", KEY + "\r\nX-Other: 1", "with spaces in the middle of it"):
        with pytest.raises(ValueError, match="whole key"):
            personal.save(settings.secrets_dir, key, ENDS, TODAY)
    for ends in (TODAY, TODAY + timedelta(days=400)):
        with pytest.raises(ValueError, match="date the key ends"):
            personal.save(settings.secrets_dir, KEY, ends, TODAY)


def test_connection_errors_do_not_show_the_request(settings, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise requests.ConnectionError(f"secret {KEY}")

    monkeypatch.setattr(personal.requests, "post", broken)
    with pytest.raises(ValueError, match="could not be reached") as error:
        personal.save(settings.secrets_dir, KEY, ENDS, TODAY)
    assert KEY not in str(error.value) and error.value.__suppress_context__


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ([{"calendarDate": "2030-06-14", "totalSteps": 8000}], True),
        ({"sleepTimeSeconds": 27000}, True),
        ([{"totalSteps": None, "stepGoal": 7500, "userProfilePK": 12}], False),
        ({"heartRateValues": [[1907625600000, None]]}, False),
        ({"heartRateValues": [[1907625600000, 52]]}, True),
        ({"message": "none", "complete": True, "totalSteps": 0}, False),
        ([], False),
    ],
)
def test_only_measurements_count_as_data(reply, expected) -> None:
    assert personal.has_data(reply) is expected


def test_trial_says_what_is_there_and_how_far_back(settings, garmin) -> None:
    def sleep(url):
        recent = any(f"endDate={year}" in url for year in ("2030", "2029", "2028", "2027"))
        return Reply(200, [{"calendarDate": "2030-06-14", "score": 81 if recent else None}])

    garmin.answers = {
        "/activities/search/": Reply(200, [{"activityId": 1234567, "distance": 5000.0}]),
        "/files/activity/1234567": Reply(200, None, b"PK\x03\x04fake"),
        "dailySleepSummariesByDate?": sleep,
        "/hrv/daily/": Reply(200, {"hrvSummaries": []}),
        "/stats/stress/": Reply(400, ""),
        "/maxmet/": Reply(403, {}),
        "/weight/all/": Reply(401, ""),
        "/daily/spo2/": Reply(204, ""),
    }
    personal.save(settings.secrets_dir, KEY, ENDS, TODAY)
    trial = run(settings)
    results = trial["results"]
    assert trial["state"] == "done" and set(results) == set(personal.CHECKS)
    assert results["activities"]["state"] == results["fit_file"]["state"] == "available"
    assert results["sleep"] == {"state": "available", "codes": [200], "years": 3}
    assert results["hrv"]["state"] == "empty" and "years" not in results["hrv"]
    assert results["stress"]["state"] == "unclear"
    assert results["vo2max"]["state"] == results["readiness"]["state"] == "missing"
    # One address that says 401 does not end the test while the key itself still works.
    assert results["weight"]["state"] == "missing" and results["spo2"]["state"] == "empty"
    # No measurement, activity number, key or token is kept.
    for private in ("81", "1234567", KEY, TOKEN):
        assert private not in json.dumps(results)


@pytest.mark.parametrize(("code", "reason"), [(429, "rate_limit")])
def test_trial_stops_when_garmin_says_so(settings, garmin, code, reason) -> None:
    personal.save(settings.secrets_dir, KEY, ENDS, TODAY)
    garmin.answers = {"dailyHeartRate": Reply(code, "")}
    trial = run(settings)
    assert (trial["state"], trial["reason"]) == ("stopped", reason)
    assert "dailyHeartRate" in garmin.calls[-1]


def test_trial_stops_when_the_key_no_longer_works(settings, garmin) -> None:
    personal.save(settings.secrets_dir, KEY, ENDS, TODAY)

    def withdrawn(_url):
        garmin.token = Reply(401, "")
        return Reply(401, "")

    garmin.answers = {"dailyHeartRate": withdrawn}
    trial = run(settings)
    assert (trial["state"], trial["reason"]) == ("stopped", "refused")


def test_a_token_in_json_is_taken_too(settings, garmin) -> None:
    garmin.token = Reply(200, {"access_token": TOKEN})
    assert personal.save(settings.secrets_dir, KEY, ENDS, TODAY)["set"] is True


def test_removing_the_key_ends_the_trial(settings, garmin) -> None:
    personal.save(settings.secrets_dir, KEY, ENDS, TODAY)

    def gone(_url):
        personal.clear(settings.secrets_dir)
        return Reply(404, {})

    garmin.answers = {"/activities/search/": gone}
    assert run(settings) is None
    assert len(garmin.calls) == 1


def test_an_unexpected_error_is_logged_without_details(settings, garmin, caplog) -> None:
    personal.save(settings.secrets_dir, KEY, ENDS, TODAY)

    def broken(_url):
        raise RuntimeError(KEY)

    garmin.answers = {"/activities/search/": broken}
    with caplog.at_level(logging.DEBUG):
        assert run(settings)["reason"] == "failed"
    assert "RuntimeError" in caplog.text and KEY not in caplog.text


def test_a_trial_cut_off_by_a_restart_can_start_again(settings, garmin) -> None:
    personal.save(settings.secrets_dir, KEY, ENDS, TODAY)
    personal._store(settings.secrets_dir).set(
        personal.TRIAL,
        {"state": "running", "started": "2020-01-01T00:00:00+00:00", "results": {}, "reason": None},
    )
    assert personal.status(settings.secrets_dir, TODAY)["trial"]["reason"] == "interrupted"


def test_portal_saves_tests_and_removes(env, garmin, monkeypatch) -> None:
    settings = replace(load_settings(), server={"public_url": f"https://{HOST}"})
    runtime = Runtime.open(settings)
    runtime.migrate()
    monkeypatch.setattr(personal, "PAUSE_SECONDS", 0)
    ends = (today_in(settings.timezone) + timedelta(days=300)).isoformat()
    try:
        client = TestClient(create_portal_app(runtime), base_url=f"https://{HOST}:8447")
        path = "/api/sources/garmin/key"
        assert client.post(f"{path}/trial", headers=WRITE).status_code == 400
        saved = client.post(path, json={"api_key": KEY, "expires": ends}, headers=WRITE)
        assert saved.status_code == 200, saved.text
        assert saved.json()["data"]["days_left"] == 300
        # Disconnecting the normal sign-in leaves the backup key.
        assert client.post("/api/sources/garmin/disconnect", headers=WRITE).status_code == 200
        started = client.post(f"{path}/trial", headers=WRITE)
        assert started.status_code == 200
        page = client.get("/api/settings").json()["data"]
        row = next(source for source in page["sources"] if source["id"] == "garmin")
        assert row["personal_key"]["set"] is True
        for body in (saved.text, started.text, json.dumps(page)):
            assert KEY not in body and TOKEN not in body
        # An error page of the framework must not echo a rejected key either.
        for body in (
            {"api_key": KEY, "expires": "never"},
            {"api_key": KEY},
            {"api_key": KEY * 400, "expires": ends},
        ):
            bad = client.post(path, json=body, headers=WRITE)
            assert bad.status_code in (400, 422) and KEY not in bad.text
        removed = client.post(f"{path}/remove", headers=WRITE)
        assert removed.json()["data"]["set"] is False
    finally:
        runtime.close()
