"""The athlete's own key for Garmin's official Personal API (#907), kept as a backup.

This is step 1: save the key, check it with Garmin, and run a trial that finds out which data
the key gives and how far back it goes. Nothing read here is stored as health data and no
source uses the key: the trial keeps only, per kind of data, whether it was there.

The key lives in the encrypted secret store (``secrets/garmin_personal/key.enc``). It is sent
to Garmin's token endpoint only, and never logged or returned. The access token it buys lasts
at most a day and stays in memory.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now

BASE = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
STORE = "garmin_personal"
DOCUMENT = "key"
TRIAL = "trial"
TIMEOUT = (15.0, 30.0)
PAUSE_SECONDS = 1.0  # Garmin publishes no limits: one call at a time, unhurried
TRIAL_MINUTES = 15  # a trial that is older and not finished was cut off by a restart
HISTORY_YEARS = (1, 2, 3, 5, 8, 10)
UNREACHABLE = "Garmin could not be reached. Try again later."
KEY = re.compile(r"[\x21-\x7e]{16,8192}")  # printable, no spaces: safe inside a header

log = logging.getLogger(__name__)

# What the trial asks for. {day}, {start} and {end} are filled in (a week, inside every known
# limit per request). Several addresses for one kind: Garmin's list of endpoints is not public
# text, so the first that answers with data counts.
CHECKS: dict[str, tuple[str, ...]] = {
    "activities": ("/activitylist-service/activities/search/activities?start=0&limit=1",),
    "fit_file": ("/download-service/files/activity/{activity}",),
    "summary": (
        "/usersummary-service/v2/dailysummaries?startDate={start}&endDate={end}",
        "/usersummary-service/v2/dailysummaries/{start}/{end}",
    ),
    "sleep": (
        "/sleep-service/sleep/dailySleepSummariesByDate?startDate={start}&endDate={end}",
        "/sleep-service/sleep/dailySleepSummariesByDate/{start}/{end}",
        "/wellness-service/wellness/dailySleepData?date={day}",
    ),
    "hrv": ("/hrv-service/hrv/daily/{start}/{end}", "/hrv-service/hrv/{day}"),
    "heart_rate": ("/wellness-service/wellness/dailyHeartRate?date={day}",),
    "stress": ("/usersummary-service/stats/stress/daily/{start}/{end}",),
    "body_battery": (
        "/wellness-service/wellness/bodyBattery/reports/daily?startDate={start}&endDate={end}",
    ),
    "steps": ("/usersummary-service/stats/steps/daily/{start}/{end}",),
    "spo2": ("/wellness-service/wellness/daily/spo2/{day}",),
    "weight": ("/weight-service/weight/all/{start}/{end}",),
    "vo2max": ("/metrics-service/metrics/maxmet/daily/{start}/{end}",),
    "fitness_age": ("/fitnessage-service/fitnessage/{day}",),
    "readiness": ("/metrics-service/metrics/trainingreadiness/{day}",),
    "training_status": ("/metrics-service/metrics/trainingstatus/aggregated/{day}",),
    "race_predictions": ("/metrics-service/metrics/racepredictions/latest",),
    "endurance_score": ("/metrics-service/metrics/endurancescore?calendarDate={day}",),
}
HISTORY = ("sleep", "hrv", "heart_rate", "steps")
# Numbers that only say which day or account was asked for, or a goal: not a measurement.
_NOT_DATA = re.compile(
    r"(date|timestamp\w*|gmt|local|id|pk|key|version|offset)$|goal|^(start|end)(time)?$",
    re.IGNORECASE,
)
_EPOCH = 10**11  # larger numbers are moments in milliseconds


class GarminKeyError(ValueError):
    """A message for the athlete; never holds the key or a token."""

    def __init__(self, message: str, reason: str = "refused") -> None:
        super().__init__(message)
        self.reason = reason  # why a trial stopped


class _Stop(Exception):
    """Garmin asked to slow down, or the key was removed or replaced: end the trial."""


def _store(secrets_dir: Path) -> SecretStore:
    return SecretStore(secrets_dir, STORE)


def _token(key: str) -> str:
    try:
        reply = requests.post(
            BASE + TOKEN_PATH,
            headers={"Authorization": f"ApiKey {key}", "User-Agent": "VibeSynergy"},
            timeout=TIMEOUT,
            allow_redirects=False,
        )
    except requests.RequestException:
        raise GarminKeyError(UNREACHABLE, "failed") from None
    if reply.status_code == 429:
        raise GarminKeyError("Garmin asks to slow down. Try again in an hour.", "rate_limit")
    if reply.status_code >= 500:
        raise GarminKeyError(UNREACHABLE, "failed")
    # The reply is described as the token in plain text; take the usual JSON form as well.
    token = reply.text.strip().strip('"')
    if token.startswith("{"):
        try:
            token = str(json.loads(token).get("access_token") or "")
        except ValueError:
            token = ""
    if reply.status_code not in (200, 201) or not KEY.fullmatch(token) or token.count(".") != 2:
        raise GarminKeyError("Garmin does not accept this key. Copy it again or make a new one.")
    return token


def save(secrets_dir: Path, key: str, expires: date | None, today: date) -> dict[str, Any]:
    """Check the key with Garmin and store it. A refused key leaves the stored one alone."""
    key = key.strip()
    if not KEY.fullmatch(key):
        raise GarminKeyError("Paste the whole key from Garmin.")
    if expires is None or not today < expires <= today + timedelta(days=366):
        raise GarminKeyError("Enter the date the key ends, at most a year from now.")
    _token(key)
    store = _store(secrets_dir)
    with store.lock(DOCUMENT):
        store.set(DOCUMENT, {"api_key": key, "expires": expires.isoformat()})
        store.delete(TRIAL)
    return status(secrets_dir, today)


def clear(secrets_dir: Path) -> None:
    store = _store(secrets_dir)
    with store.lock(DOCUMENT):
        store.delete(DOCUMENT)
        store.delete(TRIAL)


def status(secrets_dir: Path, today: date) -> dict[str, Any]:
    """What the page may know: whether a key is set, when it ends and what the trial found."""
    store = _store(secrets_dir)
    found = store.get(DOCUMENT)
    if not found:
        return {"set": False, "expires": None, "days_left": None, "trial": None}
    trial = store.get(TRIAL)
    if trial and trial["state"] == "running" and _cut_off(trial):
        trial = {**trial, "state": "stopped", "reason": "interrupted"}
    return {
        "set": True,
        "expires": found["expires"],
        "days_left": (date.fromisoformat(found["expires"]) - today).days,
        "trial": trial,
    }


def _cut_off(trial: dict[str, Any]) -> bool:
    age = utc_now() - datetime.fromisoformat(trial["started"])
    return age > timedelta(minutes=TRIAL_MINUTES)


def has_data(value: Any, name: str = "") -> bool:
    """Whether a reply holds a measurement (a number), not just the dates that were asked for."""
    if isinstance(value, dict):
        return any(has_data(item, str(key)) for key, item in value.items())
    if isinstance(value, list):
        return any(has_data(item, name) for item in value)
    if isinstance(value, bool) or not isinstance(value, int | float) or value == 0:
        return False
    return abs(value) < _EPOCH and not _NOT_DATA.search(name)


def _get(token: str, path: str) -> tuple[int, Any]:
    """Status and content (JSON, or bytes for a file); 0 when the call itself failed."""
    try:
        reply = requests.get(
            BASE + path,
            headers={"Authorization": f"Bearer {token}", "User-Agent": "VibeSynergy"},
            timeout=TIMEOUT,
            allow_redirects=False,
        )
    except requests.RequestException:
        return 0, None
    if reply.status_code == 429:
        raise _Stop("rate_limit")
    if reply.status_code != 200:
        return reply.status_code, None
    if reply.content[:2] == b"PK":  # the zip around an original FIT file
        return 200, reply.content
    try:
        return 200, reply.json()
    except ValueError:
        return 200, None


def _verdict(codes: list[int]) -> str:
    if 200 in codes or 204 in codes:
        return "empty"
    if codes and all(code in (401, 403, 404) for code in codes):
        return "missing"
    return "unclear"


def _probe(
    key: str, today: date, pause: Callable[[float], None], report: Callable[[dict], None]
) -> None:
    """Ask for every kind once, then for a week in earlier years. Reports as it goes."""
    results: dict[str, Any] = {}
    worked: dict[str, str] = {}
    activity: str | None = None
    token = _token(key)
    checked = False

    def ask(path: str) -> tuple[int, Any]:
        """One call. A 401 can mean this address only: the first one checks the key again,
        which ends the trial when Garmin no longer takes it."""
        nonlocal token, checked
        code, body = _get(token, path)
        pause(PAUSE_SECONDS)
        if code == 401 and not checked:
            checked = True
            token = _token(key)
            code, body = _get(token, path)
            pause(PAUSE_SECONDS)
        return code, body

    def fill(path: str, end: date) -> str:
        week = end - timedelta(days=6)
        return path.format(day=end, start=week, end=end, activity=activity)

    yesterday = today - timedelta(days=1)
    for kind, paths in CHECKS.items():
        if kind == "fit_file" and activity is None:
            results[kind] = {"state": "unclear", "codes": []}
            continue
        codes: list[int] = []
        state = None
        for path in paths:
            code, body = ask(fill(path, yesterday))
            codes.append(code)
            if isinstance(body, bytes) or has_data(body):
                state, worked[kind] = "available", path
                if kind == "activities" and isinstance(body, list) and isinstance(body[0], dict):
                    number = str(body[0].get("activityId") or "")
                    activity = number if number.isdigit() else None
                break
        results[kind] = {"state": state or _verdict(codes), "codes": codes}
        report(results)
    for kind in HISTORY:
        if kind not in worked:
            continue
        for years in HISTORY_YEARS:
            code, body = ask(fill(worked[kind], yesterday - timedelta(days=365 * years)))
            if code == 200 and has_data(body):
                results[kind]["years"] = years
            report(results)


def run_trial(
    secrets_dir: Path, today: date, started: str, pause: Callable[[float], None] = time.sleep
) -> None:
    store = _store(secrets_dir)

    def write(state: str, results: dict[str, Any], reason: str | None = None) -> bool:
        # Only while this trial is the current one: the key may be gone or replaced by now.
        with store.lock(DOCUMENT):
            current = store.get(TRIAL)
            if not current or current["started"] != started:
                return False
            document = {"state": state, "started": started, "results": results}
            store.set(TRIAL, {**document, "reason": reason})
            return True

    latest: dict[str, Any] = {}

    def report(results: dict[str, Any]) -> None:
        latest.update(results)
        if not write("running", latest):
            raise _Stop("replaced")  # the key was removed or replaced: ask nothing more

    try:
        found = store.get(DOCUMENT)
        if not found:
            return
        _probe(found["api_key"], today, pause, report)
        write("done", latest)
    except _Stop as exc:
        write("stopped", latest, str(exc))
    except GarminKeyError as exc:
        write("stopped", latest, exc.reason)
    except Exception as exc:
        # The type only: a message could quote a request.
        log.error("Garmin key trial failed: %s", type(exc).__name__)
        write("stopped", latest, "failed")


def start_trial(secrets_dir: Path, today: date) -> dict[str, Any]:
    """Start the trial in the background; one at a time."""
    store = _store(secrets_dir)
    with store.lock(DOCUMENT):
        if not store.get(DOCUMENT):
            raise GarminKeyError("Save your Garmin key first.")
        current = store.get(TRIAL)
        if current and current["state"] == "running" and not _cut_off(current):
            return status(secrets_dir, today)
        started = utc_now().isoformat()
        store.set(TRIAL, {"state": "running", "started": started, "results": {}, "reason": None})
    threading.Thread(
        target=run_trial, args=(secrets_dir, today, started), name="garmin-key-trial", daemon=True
    ).start()
    return status(secrets_dir, today)
