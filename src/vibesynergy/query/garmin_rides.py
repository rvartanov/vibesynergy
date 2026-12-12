"""Indoor rides from intervals.icu to Garmin Connect, once each (#477).

MyWhoosh has no link to Garmin Connect, but its rides reach intervals.icu, which keeps the
file the ride was uploaded as. With the switch on (portal preference ``garmin_rides``, off by
default), a new ride of ``ICU_TYPES`` from one of ``ICU_SOURCES`` is read from the intervals.icu
activities VibeSynergy already holds, its original FIT file is fetched (read only) and uploaded
to Garmin once, so Garmin's training load, recovery and training status include it.

The rules for a write to Garmin apply here as everywhere:

- Only rides that start after the switch went on (``garmin_rides_since``); there is no
  backfill.
- A ride Garmin already has (same start within ``MATCH_SECONDS``, duration within
  ``DURATION_TOLERANCE``, or a Garmin activity that covers at least ``OVERLAP_SHARE`` of the
  longer of the two: a bike computer that recorded the same session, started a few minutes
  earlier and stopped later) is skipped, checked on what VibeSynergy has read and then on Garmin
  itself. Garmin refusing a duplicate file counts as the same.
- After the upload the new Garmin activity is read back and its id stored in the ledger
  (``garmin_upload_ledger``); that id is what an undo may delete. VibeSynergy never changes or
  deletes an activity that is not in its ledger.
- Every upload is a line in the audit log (``garmin.ride_upload``).
- A ride is tried again after a failure, never twice after a success.

A ride that only came in through Strava has no file on intervals.icu: it is skipped, and the
ledger says so.
"""

from __future__ import annotations

import hashlib
import logging
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import activity, audit_log, garmin_upload_ledger, raw_item

log = logging.getLogger(__name__)

JOB = "garmin_rides"
PREF = "garmin_rides"
SINCE_PREF = "garmin_rides_since"
ACTION = "garmin.ride_upload"

# The intervals.icu activity types and sources that count. More indoor apps are a longer
# ``ICU_SOURCES`` (matched in lower case against the activity's source and device fields).
ICU_TYPES = ("VirtualRide",)
ICU_SOURCES = ("mywhoosh",)
_SOURCE_FIELDS = ("source", "oauth_client_name", "device_name", "external_id")
# A file intervals.icu got through Strava is not the original: never sent.
_NO_FILE_SOURCES = ("strava",)

MATCH_SECONDS = 120
DURATION_TOLERANCE = 0.02
OVERLAP_SHARE = 0.8
# How far back a recording of the same session can have started (for the read-back query).
LOOK_BACK = timedelta(hours=6)
MAX_PER_RUN = 5
RETRY_AFTER = timedelta(hours=1)
GIVE_UP_AFTER = timedelta(days=3)
READ_BACK_TRIES = 3
READ_BACK_WAIT_S = 3.0

SENT = "sent"
UNVERIFIED = "unverified"
SKIPPED = "skipped"
NO_FILE = "no_file"
FAILED = "failed"
REMOVED = "removed"
_RETRY_STATES = (FAILED, NO_FILE)


class RideError(Exception):
    """One ride was not sent; the message is what the status line shows."""


# Switch and gates -----------------------------------------------------------------------


def enabled(data_dir: Path) -> bool:
    from vibesynergy.portal import prefs

    return prefs.load(data_dir).get(PREF) is True


def set_enabled(data_dir: Path, on: bool, now: datetime | None = None) -> None:
    """Switch on or off. Switching on starts the clock again: only rides after it are sent."""
    from vibesynergy.portal import prefs

    changes: dict[str, Any] = {PREF: on}
    if on and not enabled(data_dir):
        changes[SINCE_PREF] = (now or utc_now()).isoformat()
    prefs.save(data_dir, changes)


def _since(data_dir: Path, now: datetime) -> datetime:
    """When the switch went on. A switch that was set without it starts now, so switching on
    never backfills."""
    from vibesynergy.portal import prefs

    stored = prefs.load(data_dir).get(SINCE_PREF)
    if isinstance(stored, str):
        try:
            return datetime.fromisoformat(stored).astimezone(UTC)
        except ValueError:
            pass
    prefs.save(data_dir, {SINCE_PREF: now.isoformat()})
    return now


def garmin_ready(rt) -> bool:
    try:
        return "garmin" in rt.registry.enabled_ids() and rt.registry.get("garmin").configured()
    except Exception:
        return False


def _connected(rt) -> bool:
    try:
        return (
            garmin_ready(rt)
            and "intervals_icu" in rt.registry.enabled_ids()
            and rt.registry.get("intervals_icu").configured()
        )
    except Exception:
        return False


def due(rt) -> bool:
    return enabled(rt.settings.data_dir) and _connected(rt)


# Choosing the rides ---------------------------------------------------------------------


def _parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def _number(value: Any) -> float | None:
    ok = isinstance(value, int | float) and not isinstance(value, bool)
    return float(value) if ok else None


def wanted_ride(item: dict[str, Any]) -> bool:
    """An indoor ride from an app on the list (by type, then source, never by name alone)."""
    if item.get("type") not in ICU_TYPES:
        return False
    text = " ".join(str(item.get(key) or "") for key in _SOURCE_FIELDS).casefold()
    return any(source in text for source in ICU_SOURCES)


def _months(since: datetime, now: datetime) -> list[str]:
    out, day = [], date(since.year, since.month, 1)
    while day <= now.date():
        out.append(day.strftime("%Y-%m"))
        day = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def candidates(engine: Engine, raw, since: datetime, now: datetime) -> list[dict[str, Any]]:
    """New rides from the intervals.icu activities in the raw archive, oldest first."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(raw_item.c.id, raw_item.c.item_key).where(
                raw_item.c.source == "intervals_icu",
                raw_item.c.dataset == "activities",
                raw_item.c.is_current,
                raw_item.c.item_key.in_(_months(since, now)),
            )
        ).all()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        try:
            payload = raw.load(row.id).json()
        except Exception:
            log.warning("intervals.icu activities %s could not be read", row.item_key)
            continue
        for item in payload if isinstance(payload, list) else []:
            if not isinstance(item, dict) or not item.get("id") or not wanted_ride(item):
                continue
            start = _parse_utc(item.get("start_date"))
            if start is None or start < since:
                continue
            out[str(item["id"])] = {
                "id": str(item["id"]),
                "start": start,
                "elapsed_s": _number(item.get("elapsed_time")) or _number(item.get("moving_time")),
                "name": str(item.get("name") or "")[:120] or None,
                "strava_only": str(item.get("source") or "").casefold() in _NO_FILE_SOURCES,
            }
    return sorted(out.values(), key=lambda ride: ride["start"])


def _ledger(engine: Engine) -> dict[str, dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(select(garmin_upload_ledger)).mappings().all()
    return {row["icu_activity_id"]: dict(row) for row in rows}


def _should_try(row: dict[str, Any] | None, ride: dict[str, Any], now: datetime) -> bool:
    if row is None:
        return True
    if row["state"] not in _RETRY_STATES:
        return False
    updated = row["updated_at"]
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    return now - updated >= RETRY_AFTER and now - ride["start"] <= GIVE_UP_AFTER


# Is it on Garmin already ----------------------------------------------------------------


def same_ride(
    start: datetime, elapsed_s: float | None, other_start: datetime, other_s: float | None
) -> bool:
    """Same start within ``MATCH_SECONDS`` and, when both durations are known, within
    ``DURATION_TOLERANCE``; or, with both durations known, the two cover the same time for at
    least ``OVERLAP_SHARE`` of the longer one (the same session recorded twice)."""
    if abs((start - other_start).total_seconds()) <= MATCH_SECONDS:
        if not (elapsed_s and other_s):
            return True
        if abs(elapsed_s - other_s) <= DURATION_TOLERANCE * max(elapsed_s, other_s):
            return True
    if not (elapsed_s and other_s):
        return False
    end = start + timedelta(seconds=elapsed_s)
    other_end = other_start + timedelta(seconds=other_s)
    shared = (min(end, other_end) - max(start, other_start)).total_seconds()
    return shared >= OVERLAP_SHARE * max(elapsed_s, other_s)


def _read_has(engine: Engine, ride: dict[str, Any]) -> bool:
    """Garmin's activities VibeSynergy has already read."""
    start = ride["start"]
    with engine.connect() as conn:
        rows = conn.execute(
            select(activity.c.start_utc, activity.c.elapsed_s).where(
                activity.c.source == "garmin",
                activity.c.start_utc >= start - LOOK_BACK,
                activity.c.start_utc
                <= start + timedelta(seconds=max(MATCH_SECONDS, ride["elapsed_s"] or 0)),
            )
        ).all()
    return any(
        same_ride(start, ride["elapsed_s"], _aware(row.start_utc), row.elapsed_s) for row in rows
    )


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _garmin_match(api, ride: dict[str, Any]) -> int | None:
    """The id of Garmin's activity that is this ride, read from Garmin itself."""
    start = ride["start"]
    first = (start - timedelta(days=1)).date().isoformat()
    last = (start + timedelta(days=1)).date().isoformat()
    for item in api.get_activities_by_date(first, last) or []:
        other = _parse_utc(str(item.get("startTimeGMT") or "").replace(" ", "T"))
        if other is None or not item.get("activityId"):
            continue
        if same_ride(start, ride["elapsed_s"], other, _number(item.get("duration"))):
            return int(item["activityId"])
    return None


# The upload -----------------------------------------------------------------------------


def _is_fit(data: bytes) -> bool:
    return len(data) > 14 and data[8:12] == b".FIT"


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


def _put_on_garmin(api, data: bytes, sha: str) -> tuple[bool, int | None]:
    """Upload the file. Returns (Garmin already had it, the id Garmin named)."""
    with tempfile.TemporaryDirectory(prefix="vs-ride-") as folder:
        path = Path(folder) / f"{sha[:16]}.fit"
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
    fields = {
        "state": state,
        "start_utc": ride["start"],
        "elapsed_s": ride["elapsed_s"],
        "name": ride["name"],
        "updated_at": now,
        **values,
    }
    with engine.begin() as conn:
        found = conn.execute(
            select(garmin_upload_ledger.c.icu_activity_id).where(
                garmin_upload_ledger.c.icu_activity_id == ride["id"]
            )
        ).first()
        if found:
            conn.execute(
                garmin_upload_ledger.update()
                .where(garmin_upload_ledger.c.icu_activity_id == ride["id"])
                .values(**fields)
            )
        else:
            conn.execute(
                garmin_upload_ledger.insert().values(
                    icu_activity_id=ride["id"], created_at=now, **fields
                )
            )


def _audit(engine: Engine, ride: dict[str, Any], outcome: str, detail: dict[str, Any]) -> None:
    with engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="vibesynergy",
                action=ACTION,
                detail={"icu_activity_id": ride["id"], **detail},
                scope="garmin.write",
                target=ride["id"],
                outcome=outcome,
            )
        )


def send_ride(
    engine: Engine,
    ride: dict[str, Any],
    row: dict[str, Any] | None,
    icu,
    api_for: Callable[[], Any],
    now: datetime,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """One ride: the file from intervals.icu, the duplicate checks, the upload, the read-back.
    Returns the ledger state. ``api_for`` connects to Garmin only when it is needed."""
    if ride["strava_only"]:
        _save(engine, ride, now, NO_FILE, error="intervals.icu has no original file")
        return NO_FILE
    if _read_has(engine, ride):
        _save(engine, ride, now, SKIPPED, error=None)
        return SKIPPED
    data = icu.activity_file(ride["id"])
    if data is None:
        _save(engine, ride, now, NO_FILE, error="intervals.icu has no original file")
        return NO_FILE
    if not _is_fit(data):
        raise RideError("the file on intervals.icu is not a FIT file")
    sha = hashlib.sha256(data).hexdigest()
    api = api_for()
    if (existing := _garmin_match(api, ride)) is not None:
        _save(engine, ride, now, SKIPPED, error=None, file_sha256=sha, garmin_activity_id=None)
        _audit(engine, ride, "skipped", {"reason": "on_garmin", "garmin_activity_id": existing})
        return SKIPPED
    had_it, named = _put_on_garmin(api, data, sha)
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


def run(rt, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """The job: send the new rides, at most ``MAX_PER_RUN``. A failure of one ride is its
    ledger row and never stops the others or the sync."""
    if not enabled(rt.settings.data_dir):
        return {"skipped": "off"}
    if not _connected(rt):
        return {"skipped": "not_connected"}
    from vibesynergy.sources.garmin.client import connect
    from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient

    now = utc_now()
    since = _since(rt.settings.data_dir, now)
    known = _ledger(rt.engine)
    todo = [
        ride
        for ride in candidates(rt.engine, rt.raw, since, now)
        if _should_try(known.get(ride["id"]), ride, now)
    ][:MAX_PER_RUN]
    result: dict[str, Any] = {SENT: 0, UNVERIFIED: 0, SKIPPED: 0, NO_FILE: 0, FAILED: 0}
    if not todo:
        return result
    secrets = SecretStore(rt.settings.secrets_dir, "garmin")
    icu = IntervalsIcuClient.from_env()
    cached: list[Any] = []

    def api_for() -> Any:
        if not cached:
            cached.append(connect(secrets))
        return cached[0]

    with secrets.lock("activity-write"):
        for ride in todo:
            try:
                state = send_ride(
                    rt.engine, ride, known.get(ride["id"]), icu, api_for, now, sleep=sleep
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
    """The switch and its Details for Settings → Sources: counts, the last ride sent (what an
    undo may remove) and the last failure with its reason."""
    with engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(garmin_upload_ledger).order_by(garmin_upload_ledger.c.updated_at.desc())
            ).mappings()
        ]

    def ride(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["icu_activity_id"],
            "name": row["name"],
            "at": _aware(row["start_utc"]).isoformat() if row["start_utc"] else None,
            "removable": row["state"] == SENT and row["garmin_activity_id"] is not None,
        }

    sent = [r for r in rows if r["state"] in (SENT, UNVERIFIED)]
    failed = [r for r in rows if r["state"] == FAILED]
    return {
        "on": enabled(data_dir),
        "garmin_ready": garmin_ready,
        "sent": len(sent),
        "skipped": sum(1 for r in rows if r["state"] == SKIPPED),
        "last": ride(sent[0]) if sent else None,
        "failure": {**ride(failed[0]), "error": failed[0]["error"]} if failed else None,
    }


def remove(engine: Engine, icu_activity_id: str, api_for: Callable[[], Any]) -> bool:
    """Take a ride VibeSynergy sent off Garmin again. Only an activity in the ledger with its
    Garmin id read back; anything else is refused, so the athlete's own entries are never
    touched. A ride already gone from Garmin counts as removed."""
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(garmin_upload_ledger).where(
                    garmin_upload_ledger.c.icu_activity_id == icu_activity_id
                )
            )
            .mappings()
            .first()
        )
    if row is None or row["state"] != SENT or row["garmin_activity_id"] is None:
        return False
    ride = {
        "id": icu_activity_id,
        "start": row["start_utc"],
        "elapsed_s": row["elapsed_s"],
        "name": row["name"],
    }
    try:
        api_for().delete_activity(row["garmin_activity_id"])
    except Exception as exc:
        text = str(exc)
        if "404" not in text and "NotFound" not in text:
            _audit(engine, ride, "error", {"removed": False, "error": text[:300]})
            raise
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            garmin_upload_ledger.update()
            .where(garmin_upload_ledger.c.icu_activity_id == icu_activity_id)
            .values(state=REMOVED, updated_at=now)
        )
    _audit(engine, ride, "ok", {"removed": True, "garmin_activity_id": row["garmin_activity_id"]})
    return True
