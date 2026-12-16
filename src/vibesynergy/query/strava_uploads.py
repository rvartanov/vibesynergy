"""Activities Strava is missing, uploaded to Strava once each (#559, step 2).

With the switch on (portal preference ``sync_targets.strava``, off by default), every new
activity VibeSynergy reads from a source other than Strava is uploaded to Strava once, as its
original file (Garmin's file from the raw archive, an imported file, or the file intervals.icu
keeps), through Strava's official ``POST /uploads``. It needs the ``activity:write`` scope; the
card says so and offers the sign-in that grants it. The shared rules live in ``activity_sync``;
this module has what is Strava's:

- Never a Strava activity back to Strava: the sources ``strava`` and ``strava_export``, and
  intervals.icu activities that came in through Strava, are not candidates. A copy
  VibeSynergy itself put on Garmin is not sent either.
- Garmin's own link to Strava may already push the same activity. VibeSynergy waits ``WAIT``
  after the end of the activity, so that copy has arrived and been read, then checks what
  VibeSynergy has read from Strava and Strava itself with the overlap test (the same start, or
  most of the same time span). Strava refusing a file as a duplicate counts as the same.
- Only activities that start after the switch went on (``since``); there is no backfill.
- An activity without an original file is ``no_file`` and tried again for a few days.
- After the upload Strava names the new activity; its id goes in the ledger
  (``sync_upload_ledger``, target ``strava``). When Strava is still processing the file, the
  next runs ask again (``settle``) until it names the activity or refuses the file.
  Strava's API has no call to delete an activity,
  so an undo only takes the activity off the ledger (VibeSynergy never sends it again) and the
  athlete deletes it on Strava. VibeSynergy never changes an activity that is not in its ledger.
- Every upload is a line in the audit log (``strava.activity_upload``).
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.fit.decode import fit_files_in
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
from vibesynergy.sources import oauth
from vibesynergy.store.schema import garmin_upload_ledger, raw_item, sync_upload_ledger

log = logging.getLogger(__name__)

JOB = "strava_uploads"
TARGET = "strava"
ACTION = "strava.activity_upload"
SCOPE = "activity:write"

# Strava activities VibeSynergy has read (what "Strava already has it" is checked against).
READ_SOURCES = ("strava", "strava_export")
# Activity rows that are sent from: Garmin (its original file is in the raw archive) and
# imported files.
ROW_SOURCES = ("garmin", "files")
# Which copy is sent when two sources have the same activity: the file at hand first.
_RANK = {"garmin": 0, "files": 1, common.ICU: 2}
# After the end of the activity: time for Garmin's own Strava link (or any other service) to
# put its copy on Strava and for VibeSynergy to read it.
WAIT = timedelta(hours=2)
MAX_PER_RUN = 5
UPLOAD_TRIES = 5
UPLOAD_WAIT_S = 3.0

LEDGER = Ledger(sync_upload_ledger, "activity_key", "remote_id", TARGET)
REMOVED = common.REMOVED


# Switch and gates -----------------------------------------------------------------------


def enabled(data_dir: Path) -> bool:
    return common.enabled(data_dir, TARGET)


def set_enabled(data_dir: Path, on: bool, now: datetime | None = None) -> None:
    common.set_enabled(data_dir, TARGET, on, now)


def since_of(data_dir: Path) -> datetime | None:
    return common.since_of(data_dir, TARGET)


def connected(rt) -> bool:
    """Strava is connected (tokens stored); the app must also be set."""
    try:
        return "strava" in rt.registry.enabled_ids() and rt.registry.get("strava").configured()
    except Exception:
        return False


def may_write(secrets_dir: Path) -> bool:
    """The Strava sign-in includes the permission to add activities."""
    tokens = SecretStore(secrets_dir, "strava").get(oauth.TOKENS) or {}
    return SCOPE in oauth.scope_set(tokens.get("scope"))


def ready(rt) -> bool:
    return connected(rt) and may_write(rt.settings.secrets_dir)


def due(rt) -> bool:
    return enabled(rt.settings.data_dir) and ready(rt)


def _icu_ready(rt) -> bool:
    try:
        return common.ICU in rt.registry.enabled_ids() and rt.registry.get(common.ICU).configured()
    except Exception:
        return False


# Choosing the activities ------------------------------------------------------------------


def _garmin_files(engine: Engine, ids: list[str]) -> set[str]:
    """The Garmin activity ids whose original file is in the raw archive."""
    if not ids:
        return set()
    with engine.connect() as conn:
        rows = conn.execute(
            select(raw_item.c.item_key).where(
                raw_item.c.source == "garmin",
                raw_item.c.dataset == "activity_files",
                raw_item.c.is_current,
                raw_item.c.size > 0,
                raw_item.c.item_key.in_(ids),
            )
        ).all()
    return {row.item_key for row in rows}


def _put_on_garmin_by_us(engine: Engine) -> set[str]:
    """Garmin activities VibeSynergy itself uploaded (step 1): never sent on to Strava."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(garmin_upload_ledger.c.garmin_activity_id).where(
                garmin_upload_ledger.c.state.in_((SENT, UNVERIFIED)),
                garmin_upload_ledger.c.garmin_activity_id.is_not(None),
            )
        ).all()
    return {str(row.garmin_activity_id) for row in rows}


def uploaded_ids(engine: Engine) -> set[str]:
    """Strava activities VibeSynergy itself uploaded: never sent on to another service."""
    return {
        str(row["remote_id"])
        for row in LEDGER.rows(engine).values()
        if row["state"] in (SENT, UNVERIFIED) and row["remote_id"]
    }


def candidates(
    engine: Engine, raw, since: datetime, now: datetime, icu: bool = True
) -> list[dict[str, Any]]:
    """New activities from every source VibeSynergy reads except Strava, oldest first."""
    rides = common.row_candidates(engine, since, ROW_SOURCES)
    ours = _put_on_garmin_by_us(engine)
    rides = [r for r in rides if not (r["source"] == "garmin" and r["source_id"] in ours)]
    has_file = _garmin_files(engine, [r["source_id"] for r in rides if r["source"] == "garmin"])
    for ride in rides:
        ride["no_file"] = ride["source"] == "garmin" and ride["source_id"] not in has_file
    if icu:
        rides += common.icu_candidates(engine, raw, since, now, ("strava",))
    return common.one_each(rides, _RANK)


def _waiting(ride: dict[str, Any], now: datetime) -> bool:
    end = ride["start"] + timedelta(seconds=ride["elapsed_s"] or 0)
    return now < end + WAIT


def _should_try(row: dict[str, Any] | None, ride: dict[str, Any], now: datetime) -> bool:
    return not _waiting(ride, now) and common.should_try(row, ride, now)


# Is it on Strava already -------------------------------------------------------------------


def _read_has(engine: Engine, ride: dict[str, Any]) -> bool:
    """Strava's activities VibeSynergy has already read."""
    return common.read_has(engine, ride, READ_SOURCES)


def _strava_match(client, ride: dict[str, Any]) -> str | None:
    """The id of Strava's activity that is this ride, read from Strava itself."""
    start = ride["start"]
    end = start + timedelta(seconds=max(common.MATCH_SECONDS, ride["elapsed_s"] or 0))
    items = client.get(
        "/athlete/activities",
        after=int((start - common.LOOK_BACK).timestamp()),
        before=int(end.timestamp()) + 1,
        per_page=50,
    )
    for item in items if isinstance(items, list) else []:
        other = parse_utc(item.get("start_date"))
        if other is None or not item.get("id"):
            continue
        if same_ride(start, ride["elapsed_s"], other, number(item.get("elapsed_time"))):
            return str(item["id"])
    return None


# The upload ----------------------------------------------------------------------------------


def _file_for(engine: Engine, ride: dict[str, Any], icu, raw) -> bytes | None:
    """The original file: Garmin's from the raw archive, the imported file, or the file
    intervals.icu keeps."""
    source = ride["source"]
    if source == common.ICU:
        return icu.activity_file(ride["id"]) if icu is not None else None
    if source == "files" and raw is not None and ride.get("raw_item_id"):
        return raw.load(ride["raw_item_id"]).payload
    if source == "garmin" and raw is not None:
        with engine.connect() as conn:
            found = conn.execute(
                select(raw_item.c.id).where(
                    raw_item.c.source == "garmin",
                    raw_item.c.dataset == "activity_files",
                    raw_item.c.item_key == ride["source_id"],
                    raw_item.c.is_current,
                )
            ).first()
        if found is not None:
            for _name, data in fit_files_in(raw.load(found.id).payload):
                return data
    return None


def _duplicate(text: Any) -> bool:
    return "duplicate" in str(text or "").casefold()


def _upload(client, data: bytes, kind: str, ride: dict[str, Any], sha: str, sleep) -> dict:
    """Upload and wait for Strava to make the activity. Returns the last upload status."""
    status = client.upload_activity(data, kind, external_id=f"vs-{sha[:16]}", name=ride["name"])
    for attempt in range(UPLOAD_TRIES):
        if not isinstance(status, dict) or status.get("error") or status.get("activity_id"):
            break
        if attempt:
            sleep(UPLOAD_WAIT_S)
        ident = status.get("id_str") or status.get("id")
        if not ident:
            break
        status = client.upload_status(str(ident))
    return status if isinstance(status, dict) else {}


def send_ride(
    engine: Engine,
    ride: dict[str, Any],
    client_for: Callable[[], Any],
    icu,
    now: datetime,
    sleep: Callable[[float], None] = time.sleep,
    raw=None,
) -> str:
    """One activity: the duplicate checks, the original file, the upload, the read-back.
    Returns the ledger state. ``client_for`` connects to Strava only when it is needed."""
    if _read_has(engine, ride):
        LEDGER.save(engine, ride, now, SKIPPED, error=None)
        return SKIPPED
    no_file = f"{ride['source']} has no original file"
    data = None if ride["no_file"] else _file_for(engine, ride, icu, raw)
    if data is None:
        LEDGER.save(engine, ride, now, NO_FILE, error=no_file)
        return NO_FILE
    kind = common.file_kind(data)
    if kind is None:
        raise RideError("the original file is not a FIT, TCX or GPX file")
    sha = hashlib.sha256(data).hexdigest()
    client = client_for()
    if (existing := _strava_match(client, ride)) is not None:
        LEDGER.save(engine, ride, now, SKIPPED, error=None, file_sha256=sha)
        _audit(engine, ride, "skipped", {"reason": "on_strava", "strava_activity_id": existing})
        return SKIPPED
    status = _upload(client, data, kind, ride, sha, sleep)
    if _duplicate(status.get("error")):
        LEDGER.save(engine, ride, now, SKIPPED, error=None, file_sha256=sha)
        _audit(engine, ride, "skipped", {"reason": "strava_refused_duplicate"})
        return SKIPPED
    if status.get("error"):
        raise RideError(str(status["error"]))
    found = status.get("activity_id")
    found = str(found) if found else _strava_match(client, ride)
    state = SENT if found is not None else UNVERIFIED
    upload = status.get("id_str") or status.get("id")
    LEDGER.save(
        engine,
        ride,
        now,
        state,
        error=None,
        file_sha256=sha,
        remote_id=found,
        upload_id=str(upload) if upload else None,
    )
    _audit(
        engine,
        ride,
        "ok",
        {"strava_activity_id": found, "file_sha256": sha[:16], "verified": found is not None},
    )
    return state


def _audit(engine: Engine, ride: dict[str, Any], outcome: str, detail: dict[str, Any]) -> None:
    common.audit(engine, ACTION, "strava.write", ride, outcome, detail)


def _unsettled(known: dict[str, dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Uploads Strava was still processing when the run ended: sent, the activity not named."""
    return [
        row
        for row in known.values()
        if row["state"] == UNVERIFIED
        and row["upload_id"]
        and not row["remote_id"]
        and row["start_utc"] is not None
        and now - common.aware(row["start_utc"]) <= common.GIVE_UP_AFTER
    ][:MAX_PER_RUN]


def settle(engine: Engine, row: dict[str, Any], client, now: datetime) -> str:
    """Ask Strava once more what became of an upload it was still processing: the activity
    it made goes in the ledger (so an undo can name it and no target sends it back), a
    duplicate is "Strava already has it", another refusal is a failure that is tried again.
    Nothing is uploaded here. Returns the ledger state."""
    ride = {
        "id": row["key"],
        "start": common.aware(row["start_utc"]),
        "elapsed_s": row["elapsed_s"],
        "name": row["name"],
    }
    status = client.upload_status(str(row["upload_id"]))
    status = status if isinstance(status, dict) else {}
    if found := status.get("activity_id"):
        LEDGER.save(engine, ride, now, SENT, error=None, remote_id=str(found))
        _audit(engine, ride, "ok", {"strava_activity_id": str(found), "verified": True})
        return SENT
    if _duplicate(status.get("error")):
        LEDGER.save(engine, ride, now, SKIPPED, error=None)
        _audit(engine, ride, "skipped", {"reason": "strava_refused_duplicate"})
        return SKIPPED
    if status.get("error"):
        message = str(status["error"])[:500]
        LEDGER.save(engine, ride, now, FAILED, error=message)
        _audit(engine, ride, "error", {"error": message})
        return FAILED
    return UNVERIFIED


def run(rt, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """The job: upload the new activities, at most ``MAX_PER_RUN``. A failure of one activity is
    its ledger row and never stops the others or the sync."""
    if not enabled(rt.settings.data_dir):
        return {"skipped": "off"}
    if not connected(rt):
        return {"skipped": "not_connected"}
    if not may_write(rt.settings.secrets_dir):
        return {"skipped": "no_write_permission"}
    from vibesynergy.sources.http_timeout import http_timeout_seconds
    from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient
    from vibesynergy.sources.strava.client import StravaClient

    now = utc_now()
    since = common.since(rt.settings.data_dir, TARGET, now)
    known = LEDGER.rows(rt.engine)
    with_icu = _icu_ready(rt)
    todo = [
        ride
        for ride in candidates(rt.engine, rt.raw, since, now, icu=with_icu)
        if _should_try(known.get(ride["id"]), ride, now)
        # An undone upload stays undone, also when another source now has the same activity.
        and not common.covered(known, ride, (SENT, UNVERIFIED, REMOVED))
    ][:MAX_PER_RUN]
    result: dict[str, Any] = {SENT: 0, UNVERIFIED: 0, SKIPPED: 0, NO_FILE: 0, FAILED: 0}
    unsettled = _unsettled(known, now)
    if not todo and not unsettled:
        return result
    store = SecretStore(rt.settings.secrets_dir, "strava")
    icu = IntervalsIcuClient.from_env() if with_icu else None
    cached: list[Any] = []

    def client_for() -> Any:
        if not cached:
            cached.append(StravaClient(store, timeout=http_timeout_seconds(rt.settings, "strava")))
        return cached[0]

    for row in unsettled:
        try:
            settle(rt.engine, row, client_for(), now)
        except Exception as exc:  # asked again next run
            log.warning("Strava: upload of %s not read back (%s)", row["key"], exc)
    for ride in todo:
        try:
            state = send_ride(rt.engine, ride, client_for, icu, now, sleep=sleep, raw=rt.raw)
        except Exception as exc:
            log.warning("Strava: activity %s not sent (%s)", ride["id"], exc)
            message = str(exc)[:500] or exc.__class__.__name__
            LEDGER.save(rt.engine, ride, now, FAILED, error=message)
            _audit(rt.engine, ride, "error", {"error": message})
            state = FAILED
        result[state] += 1
    return result


# What the card shows -----------------------------------------------------------------------


def card(rt) -> dict[str, Any]:
    """The Strava target of "Send missing activities" in Settings: the switch, since when, the
    counts and the ledger list (newest first). Why it cannot be switched on is ``blocked``:
    ``not_connected`` or ``no_write`` (Strava needs permission to add activities)."""
    data_dir = rt.settings.data_dir
    since = since_of(data_dir)
    blocked = (
        "not_connected"
        if not connected(rt)
        else None
        if may_write(rt.settings.secrets_dir)
        else "no_write"
    )
    return {
        "target": TARGET,
        "on": enabled(data_dir),
        "since": since.isoformat() if since else None,
        "ready": blocked is None,
        "blocked": blocked,
        **common.card_items(
            LEDGER.newest(rt.engine), lambda r: r["state"] == SENT and r["remote_id"] is not None
        ),
    }


def forget(engine: Engine, key: str) -> str | None:
    """Undo for Strava: Strava's API has no call to delete an activity, so the activity is
    only taken off the ledger (VibeSynergy never sends it again) and the athlete deletes it on
    Strava. Returns the Strava activity id, or None when the ledger has no such upload."""
    row = LEDGER.one(engine, key)
    if row is None or row["state"] != SENT or row["remote_id"] is None:
        return None
    ride = {
        "id": key,
        "start": row["start_utc"],
        "elapsed_s": row["elapsed_s"],
        "name": row["name"],
    }
    LEDGER.mark_removed(engine, key, utc_now())
    _audit(engine, ride, "ok", {"removed": True, "strava_activity_id": row["remote_id"]})
    return str(row["remote_id"])
