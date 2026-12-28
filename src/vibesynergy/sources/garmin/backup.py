"""The backup for the Garmin connection (#907): the same data through the athlete's own key.

A source of its own next to ``garmin``, like the account export: its rows say where they came
from, an activity is linked to Garmin's own copy by its number, and the normal connection
wins wherever both have a value (``derive/unify``). It fetches with the normal source's code.
Where the key only answers at another address, the reply is archived as it came and mapped
through the normal source's mapper here.

It is on only while it stands in for the normal connection. ``query/garmin_backup`` decides
that and keeps the outcome in this source's ``state`` document. The rest of the time the
source is off, so nothing is scheduled and its silence is no warning.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from vibesynergy.core.config import Settings
from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import Window
from vibesynergy.model import Record
from vibesynergy.sources.base import DatasetSpec, FetchedItem, Mapper
from vibesynergy.sources.garmin import mappers, personal
from vibesynergy.sources.garmin.client import TOKENS
from vibesynergy.sources.garmin.datasets import BY_NAME, _is_fatal
from vibesynergy.sources.garmin.source import GarminSource, Throttled, _or_empty
from vibesynergy.store.raw import RawRecord

STATE = "state"
# A next failure months later starts near today, not where the last one ended. The normal
# connection fills in the rest when it is back.
MAX_DAYS = 14
_RETRY_SECONDS = 15 * 60


def _summary(api: Any, day: str) -> dict[str, Any]:
    """The day's summary. The steps come from their own address: a plain number per day. When
    one of the two has nothing for the day, the other still counts."""

    def summary() -> Any:
        dates = {"startDate": day, "endDate": day}
        return api.connectapi("/usersummary-service/v2/dailysummaries", params=dates)

    def steps() -> Any:
        return api.connectapi(f"/usersummary-service/stats/steps/daily/{day}/{day}")

    return {"summary": _or_empty(summary), "steps": _or_empty(steps)}


def _sleep(api: Any, day: str) -> Any:
    path = "/sleep-service/sleep/dailySleepSummariesByDate"
    return api.connectapi(path, params={"startDate": day, "endDate": day})


def _heart_rate(api: Any, day: str) -> Any:
    return api.connectapi("/wellness-service/wellness/dailyHeartRate", params={"date": day})


# The kinds of data a key gives and VibeSynergy can read (docs/SOURCES.md), with the call where
# it differs from the normal connection's.
KINDS: dict[str, Callable[..., Any] | None] = {
    "activities": None,
    "activity_files": None,
    "user_summary": _summary,
    "heart_rate": _heart_rate,
    "sleep": _sleep,
    "hrv": None,
    "max_metrics": None,
    "weigh_ins": None,
}


def connected(settings: Settings) -> bool:
    """Garmin is switched on and signed in here. When it is not, that is the athlete's
    choice and no failure: the key is not used then."""
    if not settings.source_enabled("garmin"):
        return False
    return SecretStore(settings.secrets_dir, "garmin").get(TOKENS) is not None


def chosen(settings: Settings) -> list[str]:
    """The kinds the athlete also gets over the normal connection: a dataset switched off
    there stays off here. Weight comes in there under either of two names."""
    config = settings.source_config("garmin")
    only, extra = config.get("datasets"), config.get("extra_datasets", [])

    def on(name: str) -> bool:
        return name in only if only else BY_NAME[name].spec.default_enabled or name in extra

    return [n for n in KINDS if on(n) or (n == "weigh_ins" and on("body_composition"))]


def _as(raw: RawRecord, payload: Any) -> RawRecord:
    return replace(raw, payload=json.dumps(payload).encode())


def _of_day(rows: Any, day: str) -> dict[str, Any]:
    """The entry about ``day``; Garmin may answer with a neighbouring one."""
    found = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    return next((r for r in found if str(r.get("calendarDate") or "")[:10] == day), {})


# (block, field, the field of the normal connection's summary, factor)
SUMMARY = [
    ("calories", "burnedActive", "activeKilocalories", 1),
    ("calories", "burnedTotal", "totalKilocalories", 1),
    ("intensityMinutes", "moderate", "moderateIntensityMinutes", 1),
    ("intensityMinutes", "vigorous", "vigorousIntensityMinutes", 1),
    ("heartRate", "restingValue", "restingHeartRate", 1),
    ("heartRate", "minValue", "minHeartRate", 1),
    ("heartRate", "maxValue", "maxHeartRate", 1),
    ("stress", "avgLevel", "averageStressLevel", 1),
    ("stress", "restDurationInMillis", "restStressDuration", 1 / 1000),
    ("stress", "highStressDurationInMillis", "highStressDuration", 1 / 1000),
    ("bodyBattery", "maxValue", "bodyBatteryHighestValue", 1),
    ("bodyBattery", "minValue", "bodyBatteryLowestValue", 1),
    ("bodyBattery", "chargedValue", "bodyBatteryChargedValue", 1),
    ("bodyBattery", "drainedValue", "bodyBatteryDrainedValue", 1),
    ("pulseOx", "avgValue", "averageSpo2", 1),
    ("pulseOx", "minValue", "lowestSpo2", 1),
]


def map_summary(raw: RawRecord) -> Iterable[Record]:
    data = raw.json() or {}
    entry = _of_day((data.get("summary") or {}).get("data"), raw.item_key)
    steps = _of_day(data.get("steps"), raw.item_key)
    flat = {
        "totalSteps": steps.get("totalSteps"),
        "totalDistanceMeters": steps.get("totalDistance"),
    }
    for block, name, normal, factor in SUMMARY:
        value = mappers.num((entry.get(block) or {}).get(name))
        if value is not None and value >= 0:  # below zero: not measured
            flat[normal] = value * factor
    return mappers.map_user_summary(_as(raw, flat))


def map_sleep(raw: RawRecord) -> Iterable[Record]:
    """The night's totals and score. The key does not give the course of the stages."""
    return mappers.map_sleep(_as(raw, {"dailySleepDTO": _of_day(raw.json(), raw.item_key)}))


def map_weigh_ins(raw: RawRecord) -> Iterable[Record]:
    days = (raw.json() or {}).get("dailyWeightSummaries") or []
    entries = [entry for day in days for entry in day.get("allWeightMetrics") or []]
    return mappers.map_body_composition(_as(raw, {"dateWeightList": entries}))


class GarminBackupSource(GarminSource):
    id = personal.SOURCE_ID
    name = "Garmin backup key"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._session_key: dict | None = None

    @classmethod
    def switched_on(cls, settings: Settings) -> bool:
        active = personal.read(settings.secrets_dir, STATE).get("active")
        return bool(
            active and personal.read(settings.secrets_dir, personal.KEY) and connected(settings)
        )

    def datasets(self) -> Sequence[DatasetSpec]:
        return [replace(BY_NAME[name].spec, min_age_minutes=0, max_days=MAX_DAYS) for name in KINDS]

    def sync_datasets(self) -> list[DatasetSpec]:
        wanted = chosen(self.ctx.settings)
        return [spec for spec in self.datasets() if spec.name in wanted]

    def configured(self) -> bool:
        return bool(personal.read(self.ctx.settings.secrets_dir, personal.KEY))

    def authenticate(self) -> None:
        raise personal.GarminKeyError("Save your Garmin key in Settings → Sources → Garmin.")

    @property
    def api(self) -> Any:
        """The session on the key. A new key replaces it; a failed one waits before it asks
        Garmin again, as every kind of data would otherwise ask. Garmin disconnected in the
        middle of a sync ends it."""
        if not connected(self.ctx.settings):
            raise personal.GarminKeyError("Connect Garmin in Settings → Sources")
        stored = self.ctx.secrets.get(personal.KEY)
        if stored != self._session_key:
            self._api, self._login_error, self._session_key = None, None, stored
        if self._api is None:
            now = time.monotonic()
            if self._login_error and now - self._login_failed_at < _RETRY_SECONDS:
                raise self._login_error
            from vibesynergy.sources.http_timeout import http_timeout_seconds

            timeout_s = http_timeout_seconds(self.ctx.settings, self.id)
            try:
                session = personal.connect(self.ctx.secrets, request_timeout_s=timeout_s)
            except Exception as exc:
                self._login_error, self._login_failed_at = exc, now
                raise
            self._login_error = None
            self._api = Throttled(session, float(self.ctx.config.get("request_interval", 1.0)))
        return self._api

    def _call(self, name: str) -> Any:
        return KINDS[name] or super()._call(name)

    def _activity_details(self, activity_id: str, summary: dict) -> dict[str, Any]:
        """The key gives an activity's own record; laps, zones, weather, gear and exercise
        sets answer "not found". The FIT file has the laps and the samples."""
        try:
            return {"activity": self.api.get_activity(activity_id)}
        except Exception as exc:
            if _is_fatal(exc):
                raise
            return {"errors": {"activity": f"{type(exc).__name__}: {exc}"}}

    def fetch(self, dataset: DatasetSpec, window: Window | None) -> Iterator[FetchedItem]:
        yield from self._fetch(dataset, window)

    def mappers(self) -> Mapping[str, Mapper]:
        own = {"user_summary": map_summary, "sleep": map_sleep, "weigh_ins": map_weigh_ins}
        return {**{k: v for k, v in super().mappers().items() if k in KINDS}, **own}
