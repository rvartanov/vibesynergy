"""Activities intervals.icu is missing, uploaded to intervals.icu once each (#559, step 3).

With the switch on (portal preference ``sync_targets.intervals``, off by default), every new
activity VibeSynergy reads from Garmin or an imported file is uploaded to intervals.icu once,
as its original file, through intervals.icu's activity upload (the API key from Settings →
Sources). The shared rules live in ``activity_sync``; this module has what is intervals.icu's:

- Never an intervals.icu activity back to intervals.icu: the intervals.icu archive is not a
  candidate at all. A copy VibeSynergy itself put on Garmin or Strava is not sent either.
- intervals.icu may already get the activity from its own Garmin or Strava link. VibeSynergy
  waits ``WAIT`` after the end of the activity so that copy has arrived, then checks the
  activities VibeSynergy has read from intervals.icu (the raw archive) and intervals.icu's own
  activity list with the overlap test (the same start, or most of the same time span).
- Only activities that start after the switch went on (``since``); there is no backfill.
- A Strava-only activity (Strava gives no original file) and any activity without a file is
  ``no_file`` and tried again for a few days.
- After the upload intervals.icu names the new activity; its id goes in the ledger
  (``sync_upload_ledger``, target ``intervals``). Undo deletes exactly that activity on
  intervals.icu; VibeSynergy never touches an activity that is not in its ledger.
- Every upload is a line in the audit log (``intervals.activity_upload``).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import activity_sync as common
from vibesynergy.query import strava_uploads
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
from vibesynergy.store.schema import raw_item, sync_upload_ledger

log = logging.getLogger(__name__)

JOB = "intervals_uploads"
TARGET = "intervals"
ACTION = "intervals.activity_upload"

# Activity rows with an original file (Garmin's in the raw archive, imported files), and the
# rows that have none (Strava gives streams, not the file): those are ``no_file``.
ROW_SOURCES = ("garmin", "files", "strava", "strava_export")
NO_FILE_SOURCES = ("strava", "strava_export")
_RANK = {"garmin": 0, "files": 1, "strava": 2, "strava_export": 2}
# After the end of the activity: time for intervals.icu's own Garmin or Strava link to bring
# its copy.
WAIT = timedelta(hours=2)
MAX_PER_RUN = 5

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
    """intervals.icu is on and its API key and athlete id are stored."""
    try:
        return common.ICU in rt.registry.enabled_ids() and rt.registry.get(common.ICU).configured()
    except Exception:
        return False


def due(rt) -> bool:
    return enabled(rt.settings.data_dir) and connected(rt)


# Choosing the activities ------------------------------------------------------------------


def candidates(engine: Engine, since: datetime) -> list[dict[str, Any]]:
    """New activities from Garmin, imported files and Strava, oldest first."""
    rides = common.row_candidates(engine, since, ROW_SOURCES)
    ours = common.put_on_garmin_by_us(engine)
    sent_to_strava = strava_uploads.uploaded_ids(engine)
    rides = [
        r
        for r in rides
        if not (r["source"] == "garmin" and r["source_id"] in ours)
        and not (r["source"] == "strava" and r["source_id"] in sent_to_strava)
    ]
    has_file = common.garmin_files(
        engine, [r["source_id"] for r in rides if r["source"] == "garmin"]
    )
    for ride in rides:
        ride["no_file"] = ride["source"] in NO_FILE_SOURCES or (
            ride["source"] == "garmin" and ride["source_id"] not in has_file
        )
    return common.one_each(rides, _RANK)


def _waiting(ride: dict[str, Any], now: datetime) -> bool:
    end = ride["start"] + timedelta(seconds=ride["elapsed_s"] or 0)
    return now < end + WAIT


def _should_try(row: dict[str, Any] | None, ride: dict[str, Any], now: datetime) -> bool:
    return not _waiting(ride, now) and common.should_try(row, ride, now)


# Is it on intervals.icu already ---------------------------------------------------------------


def _listed(items: Any, ride: dict[str, Any]) -> str | None:
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        other = parse_utc(item.get("start_date"))
        if other is None:
            continue
        length = number(item.get("elapsed_time")) or number(item.get("moving_time"))
        if same_ride(ride["start"], ride["elapsed_s"], other, length):
            return str(item["id"])
    return None


def _read_has(engine: Engine, raw, ride: dict[str, Any]) -> str | None:
    """The intervals.icu activity VibeSynergy has already read that is this ride."""
    if raw is None:
        return None
    first = ride["start"] - common.LOOK_BACK
    last = ride["start"] + timedelta(seconds=max(common.MATCH_SECONDS, ride["elapsed_s"] or 0))
    with engine.connect() as conn:
        rows = conn.execute(
            select(raw_item.c.id).where(
                raw_item.c.source == common.ICU,
                raw_item.c.dataset == "activities",
                raw_item.c.is_current,
                raw_item.c.item_key.in_(common._months(first, last)),
            )
        ).all()
    for row in rows:
        try:
            found = _listed(raw.load(row.id).json(), ride)
        except Exception:
            continue
        if found is not None:
            return found
    return None


def _icu_match(client, ride: dict[str, Any]) -> str | None:
    """The id of intervals.icu's activity that is this ride, read from intervals.icu itself."""
    first = ride["start"] - common.LOOK_BACK
    last = ride["start"] + timedelta(seconds=ride["elapsed_s"] or 0)
    # The list is by local date, which can differ from the UTC date by a day.
    items = client.activities(first.date() - timedelta(days=1), _day_after(last.date()))
    return _listed(items, ride)


def _day_after(day: date) -> date:
    return day + timedelta(days=1)


# The upload ----------------------------------------------------------------------------------


def _file_for(engine: Engine, ride: dict[str, Any], raw) -> bytes | None:
    return None if ride["no_file"] else common.stored_file(engine, ride, raw)


def send_ride(
    engine: Engine,
    ride: dict[str, Any],
    client_for: Callable[[], Any],
    now: datetime,
    raw=None,
) -> str:
    """One activity: the duplicate checks, the original file, the upload. Returns the ledger
    state. ``client_for`` connects to intervals.icu only when it is needed."""
    if (found := _read_has(engine, raw, ride)) is not None:
        LEDGER.save(engine, ride, now, SKIPPED, error=None)
        _audit(engine, ride, "skipped", {"reason": "on_intervals", "intervals_activity_id": found})
        return SKIPPED
    data = _file_for(engine, ride, raw)
    if data is None:
        LEDGER.save(engine, ride, now, NO_FILE, error=f"{ride['source']} has no original file")
        return NO_FILE
    kind = common.file_kind(data)
    if kind is None:
        raise RideError("the original file is not a FIT, TCX or GPX file")
    sha = hashlib.sha256(data).hexdigest()
    client = client_for()
    if (existing := _icu_match(client, ride)) is not None:
        LEDGER.save(engine, ride, now, SKIPPED, error=None, file_sha256=sha)
        _audit(
            engine, ride, "skipped", {"reason": "on_intervals", "intervals_activity_id": existing}
        )
        return SKIPPED
    reply = client.upload_activity(data, kind, external_id=f"vs-{sha[:16]}", name=ride["name"])
    named = [
        str(a["id"]) for a in reply.get("activities") or [] if isinstance(a, dict) and a.get("id")
    ]
    if reply.get("created") is False:
        # intervals.icu had this very file already (it de-dupes on the file's hash) and names
        # the athlete's existing activity: nothing was made, so nothing is ours to delete.
        LEDGER.save(engine, ride, now, SKIPPED, error=None, file_sha256=sha)
        _audit(
            engine,
            ride,
            "skipped",
            {"reason": "on_intervals", "intervals_activity_id": named[0] if named else None},
        )
        return SKIPPED
    # Only the one activity intervals.icu says it made from this upload is ours to delete
    # again. A reply without an id, with several (a multisport file) or without the word that
    # it was new is kept as "not yet seen": never sent twice, and never deleted by Undo.
    found = named[0] if reply.get("created") is True and len(named) == 1 else None
    state = SENT if found is not None else UNVERIFIED
    LEDGER.save(engine, ride, now, state, error=None, file_sha256=sha, remote_id=found)
    _audit(
        engine,
        ride,
        "ok",
        {"intervals_activity_id": found, "file_sha256": sha[:16], "verified": found is not None},
    )
    return state


def _audit(engine: Engine, ride: dict[str, Any], outcome: str, detail: dict[str, Any]) -> None:
    common.audit(engine, ACTION, "intervals.write", ride, outcome, detail)


def run(rt) -> dict[str, Any]:
    """The job: upload the new activities, at most ``MAX_PER_RUN``. A failure of one activity is
    its ledger row and never stops the others or the sync."""
    if not enabled(rt.settings.data_dir):
        return {"skipped": "off"}
    if not connected(rt):
        return {"skipped": "not_connected"}
    from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient

    now = utc_now()
    since = common.since(rt.settings.data_dir, TARGET, now)
    known = LEDGER.rows(rt.engine)
    todo = [
        ride
        for ride in candidates(rt.engine, since)
        if _should_try(known.get(ride["id"]), ride, now)
        # An undone upload stays undone, also when another source now has the same activity.
        and not common.covered(known, ride, (SENT, UNVERIFIED, REMOVED))
    ][:MAX_PER_RUN]
    result: dict[str, Any] = {SENT: 0, UNVERIFIED: 0, SKIPPED: 0, NO_FILE: 0, FAILED: 0}
    cached: list[Any] = []

    def client_for() -> Any:
        if not cached:
            cached.append(IntervalsIcuClient.from_env())
        return cached[0]

    for ride in todo:
        try:
            state = send_ride(rt.engine, ride, client_for, now, raw=rt.raw)
        except Exception as exc:
            log.warning("intervals.icu: activity %s not sent (%s)", ride["id"], exc)
            message = str(exc)[:500] or exc.__class__.__name__
            LEDGER.save(rt.engine, ride, now, FAILED, error=message)
            _audit(rt.engine, ride, "error", {"error": message})
            state = FAILED
        result[state] += 1
    return result


# What the card shows -----------------------------------------------------------------------


def card(rt) -> dict[str, Any]:
    """The intervals.icu target of "Send missing activities" in Settings: the switch, since
    when, the counts and the ledger list (newest first). ``blocked`` is ``not_connected`` when
    intervals.icu is not set up."""
    data_dir = rt.settings.data_dir
    since = since_of(data_dir)
    blocked = None if connected(rt) else "not_connected"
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


def remove(engine: Engine, key: str, client_for: Callable[[], Any]) -> bool:
    """Undo: delete on intervals.icu the activity VibeSynergy uploaded. Only an activity in the
    ledger with its intervals.icu id; anything else is refused, so the athlete's own activities
    are never touched. An activity already gone counts as removed."""
    row = LEDGER.one(engine, key)
    if row is None or row["state"] != SENT or row["remote_id"] is None:
        return False
    ride = {
        "id": key,
        "start": row["start_utc"],
        "elapsed_s": row["elapsed_s"],
        "name": row["name"],
    }
    try:
        client_for().delete_activity(str(row["remote_id"]))
    except Exception as exc:
        text = str(exc)
        if "HTTP 404" not in text:
            _audit(engine, ride, "error", {"removed": False, "error": text[:300]})
            raise
    LEDGER.mark_removed(engine, key, utc_now())
    _audit(engine, ride, "ok", {"removed": True, "intervals_activity_id": row["remote_id"]})
    return True
