"""Does Garmin's data change while the watch did not sync (#125)? Read-only, on an install's
own store.

    uv run python tools/garmin_sync_probe.py --data DIR [--days 30]

or, where only the package is installed: ``python - --data DIR < tools/garmin_sync_probe.py``.

Every fetch first archives when a device last synced to Garmin (``sync_timestamp``), then the
data. A stored version that replaced another one falls in one of three groups:

- ``with sync``: that time moved between the last fetch of the old version and the new one;
- ``no sync``: that time was the same before and after, so the data changed without the watch;
- ``unclear``: the archive cannot tell (no measurement around it, or a failed one).

A fetch that is skipped while the time stands still would have been late with the ``no sync``
ones. ``new, >1 h`` counts items that appeared without a sync in the hour before: a new day at
midnight, or something entered in Garmin's app.

It opens the database with SQLite's ``mode=ro``, writes nothing and asks Garmin nothing. It
prints dataset names, counts and field names only: no values, item keys, days or times.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, select

from vibesynergy.core.config import Settings
from vibesynergy.store.blobs import BlobStore
from vibesynergy.store.schema import raw_item

DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "vibesynergy"
PROBE = "sync_timestamp"
HOUR = timedelta(hours=1)
MAX_FIELDS = 6
_FIELD = re.compile(r"[A-Za-z_]{2,40}")  # a name of the API, not an id or a date


@dataclass(frozen=True)
class Seen:
    """One device sync time, and the first and last fetch that gave it."""

    device: datetime | None  # None: the fetch of the time failed
    first: datetime
    last: datetime


@dataclass
class Row:
    with_sync: int = 0
    no_sync: int = 0
    late: int = 0  # of ``no_sync``: more than an hour after the watch's last sync
    unclear: int = 0
    new_late: int = 0
    fields: Counter[str] = field(default_factory=Counter)


def _json(blobs: BlobStore, sha256: str) -> Any:
    try:
        return json.loads(blobs.get(sha256))
    except (OSError, ValueError):  # a file of bytes, or one that is gone
        return None


def _device_time(payload: Any) -> datetime | None:
    value = payload.get("last_device_sync") if isinstance(payload, dict) else None
    try:
        found = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return found.replace(tzinfo=UTC) if found.tzinfo is None else found.astimezone(UTC)


def _versions(engine: Engine, *where: Any) -> list[Any]:
    query = select(raw_item).where(raw_item.c.source == "garmin", *where)
    with engine.connect() as conn:
        return list(conn.execute(query.order_by(raw_item.c.fetched_at, raw_item.c.id)))


def probes(engine: Engine, blobs: BlobStore) -> list[Seen]:
    return [
        Seen(_device_time(_json(blobs, row.sha256)), row.fetched_at, row.last_seen_at)
        for row in _versions(engine, raw_item.c.dataset == PROBE)
    ]


def changed_fields(old: Any, new: Any) -> set[str]:
    """The top-level fields that differ; one word when the names say nothing."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return {"(list or file)"}
    names = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
    return {k if _FIELD.fullmatch(k) else "(other)" for k in names}


def measure(engine: Engine, blobs: BlobStore, since: datetime) -> dict[str, Row]:
    seen = probes(engine, blobs)
    starts = [s.first for s in seen]

    def at(moment: datetime) -> int:
        """The index of the time that held at ``moment``; -1 before the first."""
        return bisect_right(starts, moment) - 1

    rows: dict[str, Row] = defaultdict(Row)
    if not seen:
        return rows
    start = max(since, seen[0].first)
    versions = _versions(engine, raw_item.c.dataset != PROBE, raw_item.c.last_seen_at >= start)
    by_id = {v.id: v for v in versions}
    for new in versions:
        if new.fetched_at < start:
            continue
        row, i = rows[new.dataset], at(new.fetched_at)
        now = seen[i]
        # Only a later fetch that still gives the same time proves the watch did not sync.
        known = now.device is not None and now.last >= new.fetched_at
        late = known and new.fetched_at - now.device > HOUR
        if new.supersedes is None:
            row.new_late += late
            continue
        old = by_id.get(new.supersedes)
        before = at(old.last_seen_at) if old is not None else -1
        if before < 0 or seen[before].device is None or now.device is None:
            row.unclear += 1
        elif seen[before].device != now.device:
            row.with_sync += 1
        elif not known:
            row.unclear += 1
        else:
            row.no_sync += 1
            row.late += late
            row.fields.update(changed_fields(_json(blobs, old.sha256), _json(blobs, new.sha256)))
    return rows


def report(engine: Engine, blobs: BlobStore, since: datetime) -> str:
    seen = [s for s in probes(engine, blobs) if s.last >= since]
    if not seen:
        return "No device sync times in the archive for this period."
    days = (seen[-1].last - max(since, seen[0].first)) / timedelta(days=1)
    syncs = len({s.device for s in seen if s.device})
    failed = sum(s.device is None for s in seen)
    rows = measure(engine, blobs, since)
    width = max([len(name) for name in rows] + [len("dataset")])
    heads = ("with sync", "no sync", "of which >1 h", "unclear", "new, >1 h")
    lines = [
        f"{days:.1f} days measured, {syncs} device sync times, {failed} failed measurements.",
        f"{'dataset':<{width}}" + "".join(f"  {h:>13}" for h in heads) + "  fields (no sync)",
    ]
    for name, r in sorted(rows.items(), key=lambda kv: (-kv[1].no_sync, kv[0])):
        cells = (r.with_sync, r.no_sync, r.late, r.unclear, r.new_late)
        fields = ", ".join(f"{k} {n}" for k, n in r.fields.most_common(MAX_FIELDS))
        lines.append(f"{name:<{width}}" + "".join(f"  {c:>13}" for c in cells) + f"  {fields}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--data", type=Path, default=DATA, help="the data folder of the install")
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args(argv)
    settings = Settings(config_path=args.data / "config.toml", data_dir=args.data)
    db = settings.db_path
    if not db.exists():
        raise SystemExit(f"no database in {args.data}")
    engine = create_engine(f"sqlite:///file:{db}?mode=ro&uri=true")
    since = datetime.now(UTC) - timedelta(days=args.days)
    print(report(engine, BlobStore(settings.blob_dir), since))


if __name__ == "__main__":
    main()
