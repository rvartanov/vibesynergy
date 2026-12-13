"""Activities Garmin is missing, sent to Garmin Connect once each (#477, #559).

With the switch on (portal preference ``sync_targets.garmin``, off by default), every new
activity VibeSynergy reads from a source other than Garmin is uploaded to Garmin once, so
Garmin's training load, recovery and training status are complete. The sources are the
intervals.icu activities in the raw archive (the original file is fetched, read only), imported
files (the stored file) and Strava (``NO_FILE_SOURCES``: the Strava API gives no original file
and its terms restrict passing Strava data on, so such an activity is shown as ``no_file``).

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
from vibesynergy.fit.decode import is_fit
from vibesynergy.sources.tracks import is_gpx, is_tcx
from vibesynergy.store.schema import activity, audit_log, garmin_upload_ledger, raw_item

log = logging.getLogger(__name__)

JOB = "garmin_rides"
TARGET = "garmin"
PREF = "sync_targets"
ACTION = "garmin.ride_upload"

ICU = "intervals_icu"
# Activity rows (not the raw intervals.icu archive) that are sent from: imported files, whose
# stored file is the original, and Strava, which has none (``no_file``).
FILE_SOURCES = ("files",)
NO_FILE_SOURCES = ("strava", "strava_export")
# Which copy is sent when two sources have the same activity: the original file first.
_RANK = {ICU: 0, "files": 1}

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


def _entry(data_dir: Path) -> dict[str, Any]:
    from vibesynergy.portal import prefs

    entry = (prefs.load(data_dir).get(PREF) or {}).get(TARGET)
    return entry if isinstance(entry, dict) else {}


def enabled(data_dir: Path) -> bool:
    return _entry(data_dir).get("on") is True


def set_enabled(data_dir: Path, on: bool, now: datetime | None = None) -> None:
    """Switch on or off. Switching on starts the clock again: only activities after it are sent."""
    from vibesynergy.portal import prefs

    entry = dict(_entry(data_dir))
    was = entry.get("on") is True
    entry["on"] = on
    if on and not was:
        entry["since"] = (now or utc_now()).isoformat()
    targets = dict(prefs.load(data_dir).get(PREF) or {})
    targets[TARGET] = entry
    prefs.save(data_dir, {PREF: targets})


def since_of(data_dir: Path) -> datetime | None:
    stored = _entry(data_dir).get("since")
    if isinstance(stored, str):
        try:
            return datetime.fromisoformat(stored).astimezone(UTC)
        except ValueError:
            return None
    return None


def _since(data_dir: Path, now: datetime) -> datetime:
    """When the switch went on. A switch that was set without it starts now, so switching on
    never backfills."""
    from vibesynergy.portal import prefs

    found = since_of(data_dir)
    if found is not None:
        return found
    entry = {**_entry(data_dir), "since": now.isoformat()}
    targets = {**(prefs.load(data_dir).get(PREF) or {}), TARGET: entry}
    prefs.save(data_dir, {PREF: targets})
    return now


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


def source_of(key: str) -> str:
    """The source a ledger key stands for: a bare id is intervals.icu's (as before #559)."""
    return key.split(":", 1)[0] if ":" in key else ICU


def _months(since: datetime, now: datetime) -> list[str]:
    out, day = [], date(since.year, since.month, 1)
    while day <= now.date():
        out.append(day.strftime("%Y-%m"))
        day = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _icu_candidates(engine: Engine, raw, since: datetime, now: datetime) -> list[dict[str, Any]]:
    """The intervals.icu activities in the raw archive after ``since``, except those that
    came from Garmin itself."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(raw_item.c.id, raw_item.c.item_key).where(
                raw_item.c.source == ICU,
                raw_item.c.dataset == "activities",
                raw_item.c.is_current,
                raw_item.c.item_key.in_(_months(since, now)),
            )
        ).all()
    out: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = raw.load(row.id).json()
        except Exception:
            log.warning("intervals.icu activities %s could not be read", row.item_key)
            continue
        for item in payload if isinstance(payload, list) else []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            start = _parse_utc(item.get("start_date"))
            if start is None or start < since or "garmin" in str(item.get("source") or "").lower():
                continue
            out.append(
                {
                    "id": str(item["id"]),
                    "source": ICU,
                    "start": start,
                    "elapsed_s": _number(item.get("elapsed_time"))
                    or _number(item.get("moving_time")),
                    "name": str(item.get("name") or "")[:120] or None,
                    # A file intervals.icu got through Strava is not the original.
                    "no_file": "strava" in str(item.get("source") or "").casefold(),
                }
            )
    return out


def _row_candidates(engine: Engine, since: datetime) -> list[dict[str, Any]]:
    """Activities from imported files and Strava, after ``since``."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity.c.source,
                activity.c.source_id,
                activity.c.start_utc,
                activity.c.elapsed_s,
                activity.c.name,
                activity.c.raw_item_id,
            ).where(
                activity.c.source.in_(FILE_SOURCES + NO_FILE_SOURCES),
                activity.c.start_utc >= since,
            )
        ).all()
    return [
        {
            "id": f"{row.source}:{row.source_id}",
            "source": row.source,
            "start": _aware(row.start_utc),
            "elapsed_s": row.elapsed_s,
            "name": (row.name or "")[:120] or None,
            "no_file": row.source in NO_FILE_SOURCES,
            "raw_item_id": row.raw_item_id,
        }
        for row in rows
    ]


def _one_each(rides: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same activity from two sources once: the copy with the original file first."""
    kept: list[dict[str, Any]] = []
    for ride in sorted(rides, key=lambda r: (_RANK.get(r["source"], 9), r["start"])):
        if not any(
            same_ride(ride["start"], ride["elapsed_s"], k["start"], k["elapsed_s"]) for k in kept
        ):
            kept.append(ride)
    return sorted(kept, key=lambda r: r["start"])


def candidates(
    engine: Engine, raw, since: datetime, now: datetime, icu: bool = True
) -> list[dict[str, Any]]:
    """New activities from every source VibeSynergy reads (except Garmin), oldest first."""
    rides = _row_candidates(engine, since)
    if icu:
        rides += _icu_candidates(engine, raw, since, now)
    return _one_each(rides)


def _ledger(engine: Engine) -> dict[str, dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(select(garmin_upload_ledger)).mappings().all()
    return {row["icu_activity_id"]: dict(row) for row in rows}


def _covered(known: dict[str, dict[str, Any]], ride: dict[str, Any]) -> bool:
    """Another copy of this activity was already sent to Garmin from a different source."""
    return any(
        row["state"] in (SENT, UNVERIFIED)
        and row["start_utc"] is not None
        and key != ride["id"]
        and same_ride(ride["start"], ride["elapsed_s"], _aware(row["start_utc"]), row["elapsed_s"])
        for key, row in known.items()
    )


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


def _file_kind(data: bytes) -> str | None:
    """ "fit", "tcx" or "gpx" for a file Garmin takes, else None."""
    if is_fit(data):
        return "fit"
    if is_tcx(data):
        return "tcx"
    if is_gpx(data):
        return "gpx"
    return None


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
) -> str:
    """One activity: the duplicate checks, the original file, the upload, the read-back.
    Returns the ledger state. ``api_for`` connects to Garmin only when it is needed."""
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
    since = _since(rt.settings.data_dir, now)
    known = _ledger(rt.engine)
    with_icu = _icu_ready(rt)
    todo = [
        ride
        for ride in candidates(rt.engine, rt.raw, since, now, icu=with_icu)
        if _should_try(known.get(ride["id"]), ride, now) and not _covered(known, ride)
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


LIST_LIMIT = 50


def card(engine: Engine, data_dir: Path, garmin_ready: bool) -> dict[str, Any]:
    """The Garmin target of "Send missing activities" in Settings: the switch, since when,
    the counts and the ledger list (newest first; what an undo may remove is ``removable``)
    and the last failure with its reason."""
    with engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(garmin_upload_ledger).order_by(
                    garmin_upload_ledger.c.start_utc.desc(),
                    garmin_upload_ledger.c.updated_at.desc(),
                )
            ).mappings()
        ]

    def item(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["icu_activity_id"],
            "name": row["name"],
            "source": source_of(row["icu_activity_id"]),
            "state": row["state"],
            "at": _aware(row["start_utc"]).isoformat() if row["start_utc"] else None,
            "removable": row["state"] == SENT and row["garmin_activity_id"] is not None,
        }

    failed = [r for r in rows if r["state"] == FAILED]
    since = since_of(data_dir)
    return {
        "target": TARGET,
        "on": enabled(data_dir),
        "since": since.isoformat() if since else None,
        "garmin_ready": garmin_ready,
        "sent": sum(1 for r in rows if r["state"] in (SENT, UNVERIFIED)),
        "skipped": sum(1 for r in rows if r["state"] in (SKIPPED, NO_FILE)),
        "failure": {**item(failed[0]), "error": failed[0]["error"]} if failed else None,
        "items": [item(r) for r in rows[:LIST_LIMIT]],
    }


def remove(engine: Engine, icu_activity_id: str, api_for: Callable[[], Any]) -> bool:
    """Take an activity VibeSynergy sent off Garmin again. Only an activity in the ledger with its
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
