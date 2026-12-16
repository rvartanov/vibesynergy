"""What every "Send missing activities" target shares (#559).

A target (Garmin, Strava, later intervals.icu) is one switch in the preference
``sync_targets``: ``{"on": bool, "since": time}``. With it on, every new activity VibeSynergy
reads from another source goes to that target once, as its original file. This module has the
parts that do not depend on the target: the switch and its start time, the candidate
activities from every source, the "is it the same activity" test (same start, or most of the
same time span), the ledger that makes each upload happen once and lets an undo find it again,
the retry rules and the audit line. ``garmin_rides`` and ``strava_uploads`` build the rest.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Column, Engine, Table, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.fit.decode import fit_files_in, is_fit
from vibesynergy.sources.tracks import is_gpx, is_tcx
from vibesynergy.store.schema import (
    activity,
    audit_log,
    garmin_upload_ledger,
    raw_item,
    sync_upload_ledger,
)

log = logging.getLogger(__name__)

PREF = "sync_targets"
ICU = "intervals_icu"

MATCH_SECONDS = 120
DURATION_TOLERANCE = 0.02
OVERLAP_SHARE = 0.8
# How far back a recording of the same session can have started (for the read-back query).
LOOK_BACK = timedelta(hours=6)
RETRY_AFTER = timedelta(hours=1)
GIVE_UP_AFTER = timedelta(days=3)

SENT = "sent"
UNVERIFIED = "unverified"
SKIPPED = "skipped"
NO_FILE = "no_file"
FAILED = "failed"
REMOVED = "removed"
RETRY_STATES = (FAILED, NO_FILE)


class RideError(Exception):
    """One ride was not sent; the message is what the status line shows."""


# Switch ---------------------------------------------------------------------------------


def entry(data_dir: Path, target: str) -> dict[str, Any]:
    from vibesynergy.portal import prefs

    found = (prefs.load(data_dir).get(PREF) or {}).get(target)
    return found if isinstance(found, dict) else {}


def save_entry(data_dir: Path, target: str, value: dict[str, Any]) -> None:
    from vibesynergy.portal import prefs

    targets = {**(prefs.load(data_dir).get(PREF) or {}), target: value}
    prefs.save(data_dir, {PREF: targets})


def enabled(data_dir: Path, target: str) -> bool:
    return entry(data_dir, target).get("on") is True


def set_enabled(data_dir: Path, target: str, on: bool, now: datetime | None = None) -> None:
    """Switch on or off. Switching on starts the clock again: only activities after it are sent."""
    value = dict(entry(data_dir, target))
    was = value.get("on") is True
    value["on"] = on
    if on and not was:
        value["since"] = (now or utc_now()).isoformat()
    save_entry(data_dir, target, value)


def since_of(data_dir: Path, target: str) -> datetime | None:
    stored = entry(data_dir, target).get("since")
    if isinstance(stored, str):
        try:
            return datetime.fromisoformat(stored).astimezone(UTC)
        except ValueError:
            return None
    return None


def since(data_dir: Path, target: str, now: datetime) -> datetime:
    """When the switch went on. A switch that was set without it starts now, so switching on
    never backfills."""
    found = since_of(data_dir, target)
    if found is not None:
        return found
    save_entry(data_dir, target, {**entry(data_dir, target), "since": now.isoformat()})
    return now


def file_kind(data: bytes) -> str | None:
    """ "fit", "tcx" or "gpx" for a file a target takes, else None."""
    if is_fit(data):
        return "fit"
    if is_tcx(data):
        return "tcx"
    if is_gpx(data):
        return "gpx"
    return None


# Small helpers --------------------------------------------------------------------------


def parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def number(value: Any) -> float | None:
    ok = isinstance(value, int | float) and not isinstance(value, bool)
    return float(value) if ok else None


def aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def source_of(key: str) -> str:
    """The source a ledger key stands for: a bare id is intervals.icu's (as before #559)."""
    return key.split(":", 1)[0] if ":" in key else ICU


def _months(since_: datetime, now: datetime) -> list[str]:
    out, day = [], date(since_.year, since_.month, 1)
    while day <= now.date():
        out.append(day.strftime("%Y-%m"))
        day = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


# Is it the same activity ----------------------------------------------------------------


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


def read_has(engine: Engine, ride: dict[str, Any], sources: tuple[str, ...]) -> bool:
    """The target's activities VibeSynergy has already read (``sources`` are the activity
    sources that stand for the target)."""
    start = ride["start"]
    with engine.connect() as conn:
        rows = conn.execute(
            select(activity.c.start_utc, activity.c.elapsed_s).where(
                activity.c.source.in_(sources),
                activity.c.start_utc >= start - LOOK_BACK,
                activity.c.start_utc
                <= start + timedelta(seconds=max(MATCH_SECONDS, ride["elapsed_s"] or 0)),
            )
        ).all()
    return any(
        same_ride(start, ride["elapsed_s"], aware(row.start_utc), row.elapsed_s) for row in rows
    )


# Candidates -----------------------------------------------------------------------------


def put_on_intervals_by_us(engine: Engine) -> set[str]:
    """intervals.icu activities VibeSynergy itself uploaded (the intervals.icu target): never
    sent on to another service."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(sync_upload_ledger.c.remote_id).where(
                sync_upload_ledger.c.target == "intervals",
                sync_upload_ledger.c.state.in_((SENT, UNVERIFIED)),
                sync_upload_ledger.c.remote_id.is_not(None),
            )
        ).all()
    return {str(row.remote_id) for row in rows}


def icu_candidates(
    engine: Engine, raw, since_: datetime, now: datetime, skip_sources: tuple[str, ...]
) -> list[dict[str, Any]]:
    """The intervals.icu activities in the raw archive after ``since_``, except those whose
    ``source`` names one of ``skip_sources`` (the target itself, or Strava)."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(raw_item.c.id, raw_item.c.item_key).where(
                raw_item.c.source == ICU,
                raw_item.c.dataset == "activities",
                raw_item.c.is_current,
                raw_item.c.item_key.in_(_months(since_, now)),
            )
        ).all()
    ours = put_on_intervals_by_us(engine)
    out: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = raw.load(row.id).json()
        except Exception:
            log.warning("intervals.icu activities %s could not be read", row.item_key)
            continue
        for item in payload if isinstance(payload, list) else []:
            if not isinstance(item, dict) or not item.get("id") or str(item["id"]) in ours:
                continue
            start = parse_utc(item.get("start_date"))
            origin = str(item.get("source") or "").casefold()
            if start is None or start < since_ or any(word in origin for word in skip_sources):
                continue
            out.append(
                {
                    "id": str(item["id"]),
                    "source": ICU,
                    "start": start,
                    "elapsed_s": number(item.get("elapsed_time"))
                    or number(item.get("moving_time")),
                    "name": str(item.get("name") or "")[:120] or None,
                    # A file intervals.icu got through Strava is not the original.
                    "no_file": "strava" in origin,
                }
            )
    return out


SUMMARY = (
    "sport",
    "moving_s",
    "distance_m",
    "ascent_m",
    "avg_hr",
    "max_hr",
    "avg_power",
    "avg_speed",
    "calories",
    "tz_offset_s",
    "fit_id",
    "extra",
)


def row_candidates(
    engine: Engine, since_: datetime, sources: tuple[str, ...], *, summary_of: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    """Activity rows of ``sources`` after ``since_``; the sources in ``summary_of`` carry their
    summary (to build a file from). ``no_file`` is the caller's to set."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity.c.source,
                activity.c.source_id,
                activity.c.start_utc,
                activity.c.elapsed_s,
                activity.c.name,
                activity.c.raw_item_id,
                *(activity.c[name] for name in SUMMARY),
            ).where(activity.c.source.in_(sources), activity.c.start_utc >= since_)
        ).all()
    return [
        {
            "id": f"{row.source}:{row.source_id}",
            "source": row.source,
            "source_id": row.source_id,
            "start": aware(row.start_utc),
            "elapsed_s": row.elapsed_s,
            "name": (row.name or "")[:120] or None,
            "no_file": False,
            "raw_item_id": row.raw_item_id,
            **(
                {"summary": {name: getattr(row, name) for name in SUMMARY}}
                if row.source in summary_of
                else {}
            ),
        }
        for row in rows
    ]


def garmin_files(engine: Engine, ids: list[str]) -> set[str]:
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


def put_on_garmin_by_us(engine: Engine) -> set[str]:
    """Garmin activities VibeSynergy itself uploaded (the Garmin target): never sent on."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(garmin_upload_ledger.c.garmin_activity_id).where(
                garmin_upload_ledger.c.state.in_((SENT, UNVERIFIED)),
                garmin_upload_ledger.c.garmin_activity_id.is_not(None),
            )
        ).all()
    return {str(row.garmin_activity_id) for row in rows}


def stored_file(engine: Engine, ride: dict[str, Any], raw) -> bytes | None:
    """The original file VibeSynergy keeps: an imported file, or Garmin's from the raw
    archive (an activity row of those sources); None for any other source."""
    source = ride["source"]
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


def one_each(rides: list[dict[str, Any]], rank: dict[str, int]) -> list[dict[str, Any]]:
    """The same activity from two sources once: the copy with the original file first (the
    source with the lowest ``rank``), then a copy a file can be built for, then one without."""
    kept: list[dict[str, Any]] = []
    for ride in sorted(rides, key=lambda r: (r["no_file"], rank.get(r["source"], 9), r["start"])):
        if not any(
            same_ride(ride["start"], ride["elapsed_s"], k["start"], k["elapsed_s"]) for k in kept
        ):
            kept.append(ride)
    return sorted(kept, key=lambda r: r["start"])


# Ledger ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ledger:
    """One target's ledger table. ``key`` and ``remote`` are the column names of the activity
    key and of the id the target gave the copy; ``target`` is set when the table holds several
    targets (``sync_upload_ledger``)."""

    table: Table
    key: str
    remote: str
    target: str | None = None

    def _only(self):
        return (self.table.c.target == self.target,) if self.target else ()

    def _col(self, name: str) -> Column:
        return self.table.c[name]

    def rows(self, engine: Engine) -> dict[str, dict[str, Any]]:
        with engine.connect() as conn:
            found = conn.execute(select(self.table).where(*self._only())).mappings().all()
        return {row[self.key]: self._normal(row) for row in found}

    def one(self, engine: Engine, key: str) -> dict[str, Any] | None:
        with engine.connect() as conn:
            row = (
                conn.execute(select(self.table).where(*self._only(), self._col(self.key) == key))
                .mappings()
                .first()
            )
        return self._normal(row) if row else None

    def newest(self, engine: Engine) -> list[dict[str, Any]]:
        with engine.connect() as conn:
            found = (
                conn.execute(
                    select(self.table)
                    .where(*self._only())
                    .order_by(self._col("start_utc").desc(), self._col("updated_at").desc())
                )
                .mappings()
                .all()
            )
        return [self._normal(row) for row in found]

    def _normal(self, row) -> dict[str, Any]:
        out = dict(row)
        out["key"] = out[self.key]
        out["remote_id"] = out.get(self.remote)
        return out

    def save(
        self, engine: Engine, ride: dict[str, Any], now: datetime, state: str, **values: Any
    ) -> None:
        """Write the ride's row (new or changed). ``remote_id`` names the target's copy."""
        if "remote_id" in values:
            values[self.remote] = values.pop("remote_id")
        fields = {
            "state": state,
            "start_utc": ride["start"],
            "elapsed_s": ride["elapsed_s"],
            "name": ride["name"],
            "updated_at": now,
            **values,
        }
        where = (*self._only(), self._col(self.key) == ride["id"])
        with engine.begin() as conn:
            if conn.execute(select(self._col(self.key)).where(*where)).first():
                conn.execute(self.table.update().where(*where).values(**fields))
            else:
                extra = {"target": self.target} if self.target else {}
                conn.execute(
                    self.table.insert().values(
                        **{self.key: ride["id"]}, **extra, created_at=now, **fields
                    )
                )

    def mark_removed(self, engine: Engine, key: str, now: datetime) -> None:
        with engine.begin() as conn:
            conn.execute(
                self.table.update()
                .where(*self._only(), self._col(self.key) == key)
                .values(state=REMOVED, updated_at=now)
            )


def covered(
    known: dict[str, dict[str, Any]],
    ride: dict[str, Any],
    states: tuple[str, ...] = (SENT, UNVERIFIED),
) -> bool:
    """Another copy of this activity was already sent from a different source (a ledger row
    in one of ``states``)."""
    return any(
        row["state"] in states
        and row["start_utc"] is not None
        and key != ride["id"]
        and same_ride(ride["start"], ride["elapsed_s"], aware(row["start_utc"]), row["elapsed_s"])
        for key, row in known.items()
    )


def should_try(row: dict[str, Any] | None, ride: dict[str, Any], now: datetime) -> bool:
    """New, or a failure / missing file that is due again (never after a success)."""
    if row is None:
        return True
    if row["state"] not in RETRY_STATES:
        return False
    updated = row["updated_at"]
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    return now - updated >= RETRY_AFTER and now - ride["start"] <= GIVE_UP_AFTER


def audit(
    engine: Engine,
    action: str,
    scope: str,
    ride: dict[str, Any],
    outcome: str,
    detail: dict[str, Any],
) -> None:
    with engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="vibesynergy",
                action=action,
                detail={"icu_activity_id": ride["id"], **detail},
                scope=scope,
                target=ride["id"],
                outcome=outcome,
            )
        )


LIST_LIMIT = 50


def card_items(rows: list[dict[str, Any]], removable) -> dict[str, Any]:
    """The ledger part of a target's card: counts, the last failure and the newest lines
    (``removable(row)`` says whether an undo may act on it)."""

    def item(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["key"],
            "name": row["name"],
            "source": source_of(row["key"]),
            "state": row["state"],
            "at": aware(row["start_utc"]).isoformat() if row["start_utc"] else None,
            "removable": removable(row),
        }

    failed = [r for r in rows if r["state"] == FAILED]
    return {
        "sent": sum(1 for r in rows if r["state"] in (SENT, UNVERIFIED)),
        "skipped": sum(1 for r in rows if r["state"] in (SKIPPED, NO_FILE)),
        "failure": {**item(failed[0]), "error": failed[0]["error"]} if failed else None,
        "items": [item(r) for r in rows[:LIST_LIMIT]],
    }
