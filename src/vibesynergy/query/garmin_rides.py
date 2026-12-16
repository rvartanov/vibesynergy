"""Activities Garmin is missing, sent to Garmin Connect once each (#477, #559).

With the switch on (portal preference ``sync_targets.garmin``, off by default), every new
activity VibeSynergy reads from a source other than Garmin is uploaded to Garmin once, so
Garmin's training load, recovery and training status are complete. The sources are the
intervals.icu activities in the raw archive (the original file is fetched, read only), imported
files (the stored file) and Strava. The Strava API gives no original file, so a Strava activity
is shown as ``no_file`` unless the athlete also ticks "Build a file from Strava's data" (the
target's ``strava`` flag, off by default; its terms restrict passing Strava data on, and the
athlete takes that risk). Then VibeSynergy builds a FIT file from the summary and the streams it
read (``vibesynergy.fit.encode``), or, for an activity without streams (entered by hand), adds a
manual activity with the time, distance and duration. It waits ``STRAVA_WAIT`` after the end of
the activity first, so a copy that reaches Garmin by itself (a watch, Zwift) is there to match.

The rules for a write to Garmin apply here as everywhere:

- Only activities that start after the switch went on (``since``); there is no backfill.
- An activity Garmin already has (same start within ``MATCH_SECONDS``, duration within
  ``DURATION_TOLERANCE``, or a Garmin activity that covers at least ``OVERLAP_SHARE`` of the
  longer of the two: a bike computer that recorded the same session, started a few minutes
  earlier and stopped later) is skipped, checked on what VibeSynergy has read and then on Garmin
  itself. Garmin refusing a duplicate file counts as the same. The same activity from two
  sources is sent once, from the source that has the original file.
- After the upload the new Garmin activity is read back and its id stored in the ledger
  (``garmin_upload_ledger``; its key is the intervals.icu id, or ``<source>:<id>`` for another
  source); that id is what an undo may delete. VibeSynergy never changes or deletes an activity
  that is not in its ledger.
- Every upload is a line in the audit log (``garmin.ride_upload``).
- An activity is tried again after a failure, never twice after a success.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import time
import zlib
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.fit.encode import Summary, activity_file
from vibesynergy.query import activity_sync as common
from vibesynergy.query.activity_sync import (
    FAILED,
    NO_FILE,
    SENT,
    SKIPPED,
    UNVERIFIED,
    Ledger,
    RideError,
    number,
    parse_utc,
    same_ride,
)
from vibesynergy.store.schema import garmin_upload_ledger

log = logging.getLogger(__name__)

JOB = "garmin_rides"
TARGET = "garmin"
PREF = common.PREF
ACTION = "garmin.ride_upload"

ICU = common.ICU
# Activity rows (not the raw intervals.icu archive) that are sent from: imported files, whose
# stored file is the original, and Strava, which has none (``no_file``).
FILE_SOURCES = ("files",)
NO_FILE_SOURCES = ("strava", "strava_export")
# The source VibeSynergy can build a file for, when the athlete allows it.
BUILT_SOURCE = "strava"
STRAVA_WAIT = timedelta(hours=2)
# Which copy is sent when two sources have the same activity: the original file first.
_RANK = {ICU: 0, "files": 1}

MAX_PER_RUN = 5
READ_BACK_TRIES = 3
READ_BACK_WAIT_S = 3.0

REMOVED = common.REMOVED
LEDGER = Ledger(garmin_upload_ledger, "icu_activity_id", "garmin_activity_id")


# Switch and gates -----------------------------------------------------------------------


def enabled(data_dir: Path) -> bool:
    return common.enabled(data_dir, TARGET)


def set_enabled(data_dir: Path, on: bool, now: datetime | None = None) -> None:
    """Switch on or off. Switching on starts the clock again: only activities after it are sent."""
    common.set_enabled(data_dir, TARGET, on, now)


def strava_enabled(data_dir: Path) -> bool:
    """Strava-only activities are built into a file and sent (the target's ``strava`` flag)."""
    return common.entry(data_dir, TARGET).get("strava") is True


def set_strava(data_dir: Path, on: bool) -> None:
    common.save_entry(data_dir, TARGET, {**common.entry(data_dir, TARGET), "strava": on})


def since_of(data_dir: Path) -> datetime | None:
    return common.since_of(data_dir, TARGET)


def garmin_ready(rt) -> bool:
    try:
        return "garmin" in rt.registry.enabled_ids() and rt.registry.get("garmin").configured()
    except Exception:
        return False


def _connected(rt) -> bool:
    return garmin_ready(rt)


def _icu_ready(rt) -> bool:
    try:
        return ICU in rt.registry.enabled_ids() and rt.registry.get(ICU).configured()
    except Exception:
        return False


def due(rt) -> bool:
    return enabled(rt.settings.data_dir) and _connected(rt)


# Choosing the rides ---------------------------------------------------------------------


def candidates(
    engine: Engine,
    raw,
    since: datetime,
    now: datetime,
    icu: bool = True,
    build_strava: bool = False,
) -> list[dict[str, Any]]:
    """New activities from every source VibeSynergy reads (except Garmin), oldest first."""
    rides = common.row_candidates(
        engine,
        since,
        FILE_SOURCES + NO_FILE_SOURCES,
        summary_of=(BUILT_SOURCE,) if build_strava else (),
    )
    from vibesynergy.query import strava_uploads

    # A Strava activity VibeSynergy itself uploaded (from Garmin, say) is not sent back.
    ours = strava_uploads.uploaded_ids(engine)
    rides = [r for r in rides if not (r["source"] == "strava" and r["source_id"] in ours)]
    for ride in rides:
        ride["no_file"] = ride["source"] in NO_FILE_SOURCES and not (
            build_strava and ride["source"] == BUILT_SOURCE
        )
    if icu:
        rides += common.icu_candidates(engine, raw, since, now, ("garmin",))
    return common.one_each(rides, _RANK)


def _ledger(engine: Engine) -> dict[str, dict[str, Any]]:
    return LEDGER.rows(engine)


def _waiting(ride: dict[str, Any], now: datetime) -> bool:
    """A Strava activity VibeSynergy would build a file for, still inside ``STRAVA_WAIT``."""
    if "summary" not in ride:
        return False
    end = ride["start"] + timedelta(seconds=ride["elapsed_s"] or 0)
    return now < end + STRAVA_WAIT


def _should_try(row: dict[str, Any] | None, ride: dict[str, Any], now: datetime) -> bool:
    return not _waiting(ride, now) and common.should_try(row, ride, now)


def _read_has(engine: Engine, ride: dict[str, Any]) -> bool:
    """Garmin's activities VibeSynergy has already read."""
    return common.read_has(engine, ride, ("garmin",))


def _garmin_match(api, ride: dict[str, Any]) -> int | None:
    """The id of Garmin's activity that is this ride, read from Garmin itself."""
    start = ride["start"]
    first = (start - timedelta(days=1)).date().isoformat()
    last = (start + timedelta(days=1)).date().isoformat()
    for item in api.get_activities_by_date(first, last) or []:
        other = parse_utc(str(item.get("startTimeGMT") or "").replace(" ", "T"))
        if other is None or not item.get("activityId"):
            continue
        if same_ride(start, ride["elapsed_s"], other, number(item.get("duration"))):
            return int(item["activityId"])
    return None


# The upload -----------------------------------------------------------------------------


_file_kind = common.file_kind


def _duplicate_refused(exc: Exception) -> bool:
    text = str(exc).casefold()
    return "409" in text or "duplicate" in text


def _upload_result(reply: Any) -> tuple[bool, int | None]:
    """(Garmin refused it as a duplicate, the id Garmin names for the new activity)."""
    result = reply.get("detailedImportResult") if isinstance(reply, dict) else None
    if not isinstance(result, dict):
        return False, None
    for failure in result.get("failures") or []:
        for message in (failure or {}).get("messages") or []:
            text = str((message or {}).get("content") or "").casefold()
            if (message or {}).get("code") == 202 or "duplicate" in text:
                return True, None
    for success in result.get("successes") or []:
        ident = (success or {}).get("internalId")
        if isinstance(ident, int) and not isinstance(ident, bool):
            return False, ident
    return False, None


def _put_on_garmin(api, data: bytes, sha: str, kind: str = "fit") -> tuple[bool, int | None]:
    """Upload the file. Returns (Garmin already had it, the id Garmin named)."""
    with tempfile.TemporaryDirectory(prefix="vs-ride-") as folder:
        path = Path(folder) / f"{sha[:16]}.{kind}"
        path.write_bytes(data)
        try:
            reply = api.upload_activity(str(path))
        except Exception as exc:
            if _duplicate_refused(exc):
                return True, None
            raise
    return _upload_result(reply)


def _read_back(
    api, ride: dict[str, Any], named: int | None, sleep: Callable[[float], None]
) -> int | None:
    """The Garmin activity that came from the upload, read back from Garmin. An id Garmin
    named only counts when Garmin lists it as this ride."""
    for attempt in range(READ_BACK_TRIES):
        if attempt:
            sleep(READ_BACK_WAIT_S)
        found = _garmin_match(api, ride)
        if found is not None and (named is None or named == found):
            return found
    return None


def _save(engine: Engine, ride: dict[str, Any], now: datetime, state: str, **values: Any) -> None:
    if "garmin_activity_id" in values:
        values["remote_id"] = values.pop("garmin_activity_id")
    LEDGER.save(engine, ride, now, state, **values)


def _audit(engine: Engine, ride: dict[str, Any], outcome: str, detail: dict[str, Any]) -> None:
    common.audit(engine, ACTION, "garmin.write", ride, outcome, detail)


def _built_file(ride: dict[str, Any], parquet) -> bytes | None:
    """A FIT file built from a Strava activity's summary and streams; None without streams."""
    summary = ride.get("summary") or {}
    fit_id = summary.get("fit_id")
    if parquet is None or not fit_id or not parquet.stream_path(fit_id).exists():
        return None
    table = parquet.read_stream(fit_id).to_pydict()
    times = table.pop("t", None) or []
    if not times:
        return None
    return activity_file(
        Summary(
            start=ride["start"],
            elapsed_s=ride["elapsed_s"] or (times[-1] - times[0]).total_seconds(),
            moving_s=summary.get("moving_s"),
            distance_m=summary.get("distance_m"),
            ascent_m=summary.get("ascent_m"),
            calories=summary.get("calories"),
            avg_hr=summary.get("avg_hr"),
            max_hr=summary.get("max_hr"),
            avg_power=summary.get("avg_power"),
            avg_speed=summary.get("avg_speed"),
            sport_type=summary.get("sport"),
            tz_offset_s=summary.get("tz_offset_s"),
        ),
        times,
        table,
        serial=zlib.crc32(ride["id"].encode()) or 1,
    )


# Strava's sport_type -> Garmin's activity type, for a manual activity.
_GARMIN_TYPES = {
    "run": "running",
    "trailrun": "trail_running",
    "virtualrun": "treadmill_running",
    "ride": "cycling",
    "virtualride": "virtual_ride",
    "gravelride": "gravel_cycling",
    "mountainbikeride": "mountain_biking",
    "ebikeride": "e_bike_fitness",
    "swim": "lap_swimming",
    "walk": "walking",
    "hike": "hiking",
    "weighttraining": "strength_training",
    "workout": "fitness_equipment",
    "yoga": "yoga",
    "pilates": "pilates",
    "rowing": "rowing",
    "elliptical": "elliptical",
    "stairstepper": "stair_climbing",
}


def _time_zone(extra: Any) -> str:
    """The IANA zone from Strava's ``timezone`` ("(GMT+01:00) Europe/Amsterdam"), else UTC."""
    text = str((extra or {}).get("timezone") or "") if isinstance(extra, dict) else ""
    name = text.rsplit(" ", 1)[-1]
    return name if "/" in name else "UTC"


def manual_payload(ride: dict[str, Any]) -> dict[str, Any]:
    """Garmin's manual activity for a Strava activity without streams (entered by hand):
    type, name, local start, duration and distance. Private on Garmin."""
    summary = ride.get("summary") or {}
    zone = _time_zone(summary.get("extra"))
    offset = summary.get("tz_offset_s") if zone != "UTC" else 0
    local = ride["start"] + timedelta(seconds=offset or 0)
    sport = str(summary.get("sport") or "").replace("_", "").casefold()
    return {
        "activityTypeDTO": {"typeKey": _GARMIN_TYPES.get(sport, "other")},
        "accessControlRuleDTO": {"typeId": 2, "typeKey": "private"},
        "timeZoneUnitDTO": {"unitKey": zone},
        "activityName": ride["name"] or "Activity",
        "metadataDTO": {"autoCalcCalories": True},
        "summaryDTO": {
            "startTimeLocal": local.strftime("%Y-%m-%dT%H:%M:%S.000"),
            "distance": round(summary.get("distance_m") or 0.0, 1),
            "duration": round(ride["elapsed_s"] or 0.0),
        },
    }


def _manual_id(reply: Any) -> int | None:
    ident = reply.get("activityId") if isinstance(reply, dict) else None
    return ident if isinstance(ident, int) and not isinstance(ident, bool) else None


def _file_for(ride: dict[str, Any], icu, raw) -> bytes | None:
    """The original file: read from intervals.icu, or the file that was imported."""
    if ride["source"] == ICU:
        return icu.activity_file(ride["id"]) if icu is not None else None
    if ride["source"] in FILE_SOURCES and raw is not None and ride.get("raw_item_id"):
        return raw.load(ride["raw_item_id"]).payload
    return None


def send_ride(
    engine: Engine,
    ride: dict[str, Any],
    row: dict[str, Any] | None,
    icu,
    api_for: Callable[[], Any],
    now: datetime,
    sleep: Callable[[float], None] = time.sleep,
    raw=None,
    parquet=None,
) -> str:
    """One activity: the duplicate checks, the original file, the upload, the read-back.
    Returns the ledger state. ``api_for`` connects to Garmin only when it is needed."""
    if "summary" in ride:
        return _send_built(engine, ride, api_for, now, sleep, parquet)
    if _read_has(engine, ride):
        _save(engine, ride, now, SKIPPED, error=None)
        return SKIPPED
    no_file = f"{ride['source']} has no original file"
    if ride["no_file"]:
        _save(engine, ride, now, NO_FILE, error=no_file)
        return NO_FILE
    data = _file_for(ride, icu, raw)
    if data is None:
        _save(engine, ride, now, NO_FILE, error=no_file)
        return NO_FILE
    kind = _file_kind(data)
    if kind is None:
        raise RideError("the original file is not a FIT, TCX or GPX file")
    sha = hashlib.sha256(data).hexdigest()
    api = api_for()
    if (existing := _garmin_match(api, ride)) is not None:
        _save(engine, ride, now, SKIPPED, error=None, file_sha256=sha, garmin_activity_id=None)
        _audit(engine, ride, "skipped", {"reason": "on_garmin", "garmin_activity_id": existing})
        return SKIPPED
    had_it, named = _put_on_garmin(api, data, sha, kind)
    if had_it:
        _save(engine, ride, now, SKIPPED, error=None, file_sha256=sha)
        _audit(engine, ride, "skipped", {"reason": "garmin_refused_duplicate"})
        return SKIPPED
    found = _read_back(api, ride, named, sleep)
    state = SENT if found is not None else UNVERIFIED
    _save(engine, ride, now, state, error=None, file_sha256=sha, garmin_activity_id=found)
    _audit(
        engine,
        ride,
        "ok",
        {"garmin_activity_id": found, "file_sha256": sha[:16], "verified": found is not None},
    )
    return state


def _send_built(
    engine: Engine,
    ride: dict[str, Any],
    api_for: Callable[[], Any],
    now: datetime,
    sleep: Callable[[float], None],
    parquet,
) -> str:
    """A Strava activity: a FIT file built from its streams, or a manual activity without."""
    if _read_has(engine, ride):
        _save(engine, ride, now, SKIPPED, error=None)
        return SKIPPED
    data = _built_file(ride, parquet)
    payload = None if data is not None else manual_payload(ride)
    body = data if data is not None else json.dumps(payload, sort_keys=True).encode()
    sha = hashlib.sha256(body).hexdigest()
    built = "strava_streams" if data is not None else "strava_summary"
    api = api_for()
    if (existing := _garmin_match(api, ride)) is not None:
        _save(engine, ride, now, SKIPPED, error=None, file_sha256=sha, garmin_activity_id=None)
        _audit(engine, ride, "skipped", {"reason": "on_garmin", "garmin_activity_id": existing})
        return SKIPPED
    if data is not None:
        had_it, named = _put_on_garmin(api, data, sha, "fit")
        if had_it:
            _save(engine, ride, now, SKIPPED, error=None, file_sha256=sha)
            _audit(engine, ride, "skipped", {"reason": "garmin_refused_duplicate"})
            return SKIPPED
    else:
        named = _manual_id(api.create_manual_activity_from_json(payload))
    found = _read_back(api, ride, named, sleep)
    if found is None and data is None:
        found = named  # Garmin named the manual activity it made; its list may lag
    state = SENT if found is not None else UNVERIFIED
    _save(engine, ride, now, state, error=None, file_sha256=sha, garmin_activity_id=found)
    _audit(
        engine,
        ride,
        "ok",
        {
            "garmin_activity_id": found,
            "file_sha256": sha[:16],
            "verified": found is not None,
            "built": built,
        },
    )
    return state


def run(rt, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """The job: send the new activities, at most ``MAX_PER_RUN``. A failure of one ride is its
    ledger row and never stops the others or the sync."""
    if not enabled(rt.settings.data_dir):
        return {"skipped": "off"}
    if not _connected(rt):
        return {"skipped": "not_connected"}
    from vibesynergy.sources.garmin.client import connect
    from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient

    now = utc_now()
    since = common.since(rt.settings.data_dir, TARGET, now)
    known = _ledger(rt.engine)
    with_icu = _icu_ready(rt)
    build = strava_enabled(rt.settings.data_dir)
    todo = [
        ride
        for ride in candidates(rt.engine, rt.raw, since, now, icu=with_icu, build_strava=build)
        if _should_try(known.get(ride["id"]), ride, now) and not common.covered(known, ride)
    ][:MAX_PER_RUN]
    result: dict[str, Any] = {SENT: 0, UNVERIFIED: 0, SKIPPED: 0, NO_FILE: 0, FAILED: 0}
    if not todo:
        return result
    secrets = SecretStore(rt.settings.secrets_dir, "garmin")
    icu = IntervalsIcuClient.from_env() if with_icu else None
    cached: list[Any] = []

    def api_for() -> Any:
        if not cached:
            cached.append(connect(secrets))
        return cached[0]

    with secrets.lock("activity-write"):
        for ride in todo:
            try:
                state = send_ride(
                    rt.engine,
                    ride,
                    known.get(ride["id"]),
                    icu,
                    api_for,
                    now,
                    sleep=sleep,
                    raw=rt.raw,
                    parquet=getattr(rt, "parquet", None),
                )
            except Exception as exc:
                log.warning("Garmin: ride %s not sent (%s)", ride["id"], exc)
                message = str(exc)[:500] or exc.__class__.__name__
                _save(rt.engine, ride, now, FAILED, error=message)
                _audit(rt.engine, ride, "error", {"error": message})
                state = FAILED
            result[state] += 1
    return result


# What the card shows -----------------------------------------------------------------------


def card(engine: Engine, data_dir: Path, garmin_ready: bool) -> dict[str, Any]:
    """The Garmin target of "Send missing activities" in Settings: the switch, since when,
    the counts and the ledger list (newest first; what an undo may remove is ``removable``)
    and the last failure with its reason."""
    since = since_of(data_dir)
    return {
        "target": TARGET,
        "on": enabled(data_dir),
        "strava": strava_enabled(data_dir),
        "since": since.isoformat() if since else None,
        "ready": garmin_ready,
        **common.card_items(
            LEDGER.newest(engine), lambda r: r["state"] == SENT and r["remote_id"] is not None
        ),
    }


def remove(engine: Engine, icu_activity_id: str, api_for: Callable[[], Any]) -> bool:
    """Take an activity VibeSynergy sent off Garmin again. Only an activity in the ledger with its
    Garmin id read back; anything else is refused, so the athlete's own entries are never
    touched. A ride already gone from Garmin counts as removed."""
    row = LEDGER.one(engine, icu_activity_id)
    if row is None or row["state"] != SENT or row["remote_id"] is None:
        return False
    ride = {
        "id": icu_activity_id,
        "start": row["start_utc"],
        "elapsed_s": row["elapsed_s"],
        "name": row["name"],
    }
    try:
        api_for().delete_activity(row["remote_id"])
    except Exception as exc:
        text = str(exc)
        if "404" not in text and "NotFound" not in text:
            _audit(engine, ride, "error", {"removed": False, "error": text[:300]})
            raise
    LEDGER.mark_removed(engine, icu_activity_id, utc_now())
    _audit(engine, ride, "ok", {"removed": True, "garmin_activity_id": row["remote_id"]})
    return True
