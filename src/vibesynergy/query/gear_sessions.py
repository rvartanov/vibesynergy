"""One gear per session (#1227): a session that two devices or services recorded is on one
bike or one pair of shoes, once.

Which records are one session is the rule of every other total (``training.second_records``).
Its gear is your own choice on either record (the latest one when they differ), else the gear a
service gave, else the sport's default. ``adjustments`` is what that adds to, or takes off,
the totals a service reports itself; those stay as the service gives them, also when it
counted both records.

Before this rule every record counted for itself, so a total could hold a session twice, and
so could the distance a maintenance item keeps from its last service. ``correct`` takes the
same distance off those, as it was at that service: "since the last service" then stays true.
It works out the whole total of that moment from what is kept, and changes an item only when
what is stored is that total; any other value is left alone, and said (``_Past``). It does an
item once (``gear_service.counted_at``) and keeps what was there (``last_km_before``) for
``undo``."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from itertools import product
from typing import Any

from sqlalchemy import Engine, func, inspect, not_, or_, select

from vibesynergy.query import gear_cache
from vibesynergy.store.raw import RawStore
from vibesynergy.store.schema import (
    activity,
    activity_latency,
    gear_change,
    gear_service,
    raw_item,
)

log = logging.getLogger(__name__)
Row = dict[str, Any]
Totals = dict[str, dict[str, Any]]
SAME_KM = 0.15  # totals are kept with one decimal


def counting_record(engine: Any, rows: list[Row]) -> dict[str, str]:
    """Per second record of a session the record that counts. ``rows``: ``group_id``,
    ``day``, ``start``, ``seconds`` and ``family``, of every activity. Kept until the
    activities change; a gear choice does not change it."""
    return gear_cache.cached(
        engine, "counting_record", lambda: _counting_record(engine, rows), activities_only=True
    )


def _counting_record(engine: Any, rows: list[Row]) -> dict[str, str]:
    from vibesynergy.query import training

    if not rows:
        return {}
    second = training.second_records(
        engine, min(r["day"] for r in rows), max(r["day"] for r in rows), read_streams=False
    )
    if not second:
        return {}
    near: dict[Any, list[Row]] = {}
    for row in rows:
        if row["group_id"] not in second and row["start"] is not None:
            near.setdefault((row["family"], row["day"]), []).append(row)
    out = {}
    for row in rows:
        if row["group_id"] not in second:
            continue
        days = (row["day"] + timedelta(days=n) for n in (-1, 0, 1))
        others = [o for day in days for o in near.get((row["family"], day), [])]
        best = max(others, key=lambda o: _shared(row, o), default=None)
        if best is not None and _shared(row, best) > 0:
            out[row["group_id"]] = best["group_id"]
    return out


def _shared(a: Row, b: Row) -> float:
    ends = (x["start"] + timedelta(seconds=float(x["seconds"] or 0)) for x in (a, b))
    return (min(ends) - max(a["start"], b["start"])).total_seconds()


def latest(own: list[tuple[str | None, datetime]]) -> str | None:
    """The gear of your latest choice; None when that was "no gear"."""
    return max(own, key=lambda choice: choice[1])[0]


def sessions(rows: Iterable[Row]) -> list[list[Row]]:
    """The records per session, the one that counts first."""
    found: dict[str, list[Row]] = {}
    for row in rows:
        records = found.setdefault(row["session"], [])
        records.insert(0 if row["group_id"] == row["session"] else len(records), row)
    return list(found.values())


def _add(out: Totals, ref: str, sign: int, metres: float, day: str) -> None:
    entry = out.setdefault(ref, {"count": 0, "m": 0.0, "last": None})
    entry["count"] += sign
    entry["m"] += sign * metres
    if sign > 0:
        entry["last"] = max(filter(None, (entry["last"], day)))


def _choice(records: list[Row]) -> tuple[str | None, str | None]:
    """The gear a session counts on and how it got it: your own choice on any of its records,
    else the gear a service gave, else a default."""
    own = [choice for r in records for choice in r["own"]]
    if own:
        return latest(own), "own"
    for how, key in (("source", "base"), ("default", "default")):
        if ref := next((r[key] for r in records if r[key]), None):
            return ref, how
    return None, None


def counted(rows: Iterable[Row]) -> dict[str, tuple[str | None, str | None]]:
    """Per record of a session that was recorded twice the gear the session counts on, for the
    page of that record. Gear a service gave a record itself stays in that service's total."""
    out = {}
    for records in sessions(rows):
        if len(records) < 2:
            continue
        ref, how = _choice(records)
        for r in records:
            out[r["group_id"]] = (r["base"], how) if how == "source" and r["base"] else (ref, how)
    return out


def adjustments(rows: Iterable[Row]) -> Totals:
    """What your choices and the defaults add to (or take off) each item's own totals, a
    session once. ``rows``: ``workouts._group_gear``."""
    out: Totals = {}
    for records in sessions(rows):
        ref, how = _choice(records)
        if how == "source":
            continue  # the service has it in its total
        given = [r for r in records if r["base"]]
        for r in given:
            if r["base"] != ref:
                _add(out, r["base"], -1, r["m"], r["date"])
        if ref and all(r["base"] != ref for r in given):
            metres = next((r["m"] for r in records if r["m"]), 0)
            _add(out, ref, 1, metres, records[0]["date"])
    return out


# The correction of what was stored before ------------------------------------------------------


def _per_record(rows: Iterable[Row]) -> Totals:
    """``adjustments`` as it was before: every record for itself."""
    out: Totals = {}
    for r in rows:
        ref = r["own"][0][0] if r["own"] else r["base"] or r["default"]
        if ref == r["base"]:
            continue
        if r["base"]:
            _add(out, r["base"], -1, r["m"], r["date"])
        if ref:
            _add(out, ref, 1, r["m"], r["date"])
    return out


def _moved(totals: Totals, ref: str) -> float:
    return totals.get(ref, {}).get("m", 0.0)


class _Past:
    """What a gear's total was at a moment, counted the old way and the new one, from what is
    kept: when each record came in, Strava's gear list of then, and the gear history."""

    def __init__(self, engine: Engine, raw: RawStore, rows: list[Row]) -> None:
        from vibesynergy.query import gear_map

        own = gear_map.own_items(engine)
        self.rows, self.raw = rows, raw
        self.mains = {i["ref"] for i in own if i["kind"] in gear_map.MAIN_KINDS}
        self.changes: dict[str, list[Any]] = {}
        self.arrived: dict[str, datetime] = {}
        self._lists: dict[str, Row] = {}
        a, kept = activity, raw_item
        with engine.connect() as conn:
            for change in conn.execute(
                select(gear_change)
                .where(gear_change.c.kind != "overwritten")  # lost to a later one, never current
                .order_by(gear_change.c.id)
            ):
                self.changes.setdefault(change.group_id, []).append(change)
            first = (
                select(kept.c.source, kept.c.dataset, kept.c.item_key)
                .add_columns(func.min(kept.c.fetched_at).label("at"))
                .group_by(kept.c.source, kept.c.dataset, kept.c.item_key)
                .subquery()
            )
            for source, ident, at in conn.execute(
                select(a.c.source, a.c.source_id, first.c.at)
                .join(kept, kept.c.id == a.c.raw_item_id)
                .join(
                    first,
                    (first.c.source == kept.c.source)
                    & (first.c.dataset == kept.c.dataset)
                    & (first.c.item_key == kept.c.item_key),
                )
            ):
                self.arrived[f"{source}:{ident}"] = at
            seen = activity_latency
            for source, ident, at in conn.execute(
                select(seen.c.source, seen.c.source_id, seen.c.fetched_at).where(
                    seen.c.fetched_at.is_not(None)
                )
            ):
                key = f"{source}:{ident}"
                self.arrived[key] = min(at, self.arrived.get(key, at))
            self.snapshots = conn.execute(
                select(kept.c.id, kept.c.fetched_at)
                .where(kept.c.source == "strava", kept.c.dataset == "gear")
                .order_by(kept.c.fetched_at, kept.c.id)
            ).all()

    def _changes(self, row: Row) -> list[Any]:
        keys = {row["group_id"], *row["sources"]}
        found = [c for key in keys for c in self.changes.get(key, [])]
        return sorted(found, key=lambda c: c.id)

    def double(self, ref: str, at: datetime) -> bool:
        """Whether a session recorded twice, from before ``at``, ever had to do with it; two
        records that are one activity now can have been two then."""
        rows = [r for r in self.rows if r["start"] is None or r["start"] <= at]
        return any(
            ref in {r["base"], r["default"], *(c[0] for c in r["own"])}
            or any(ref in {*(c.refs or []), *(c.old_refs or [])} for c in self._changes(r))
            for records in sessions(rows)
            if len(records) > 1 or len(records[0]["sources"]) > 1
            for r in records
        )

    def _own_total(self, ref: str, at: datetime) -> float | None:
        """Metres in the service's own list as it was then; None when that is not kept."""
        if not ref.startswith("strava:"):
            return 0.0
        found = next((s.id for s in reversed(self.snapshots) if s.fetched_at <= at), None)
        if found is None:
            return None
        if found not in self._lists:
            try:
                items = self.raw.load(found).json()
            except (OSError, ValueError):
                items = None
            self._lists[found] = items if isinstance(items, dict) else {}
        item = self._lists[found].get(ref.removeprefix("strava:"))
        return float(item.get("distance") or 0) if isinstance(item, dict) else None

    def _choices(self, row: Row, at: datetime) -> list[list[tuple[str | None, datetime]]]:
        """Your own choice on this record as it was at ``at``; more than one answer when the
        history leaves that open. Saving the same gear again is not in the history."""
        changes = self._changes(row)
        later = [c for c in changes if c.at > at]
        unknown = (datetime.min.replace(tzinfo=UTC), at)  # when it was chosen
        if not later:
            if all(when <= at for _ref, when in row["own"]):
                return [row["own"]]
            return [[(latest(row["own"]), when)] for when in unknown]
        earlier = [c for c in changes if c.at <= at]
        refs = list(earlier[-1].refs if earlier else later[0].old_refs or [])
        main = refs[0] if refs else None
        if main is not None and main.startswith("vs:") and main not in self.mains:
            main = None  # an extra item only
        own = [[(main, when)] for when in ([earlier[-1].at] if earlier else unknown)]
        automatic = row["base"] or row["default"]
        # The history keeps which gear it was, not whether you chose it yourself.
        return [[], *own] if main == automatic else own

    def totals(self, ref: str, at: datetime) -> tuple[float, float] | str:
        """Kilometres at ``at`` the old way and the new one, or why that is not known."""
        base = self._own_total(ref, at)
        if base is None:
            return "the gear list of that moment is not kept"
        rows = []
        for r in self.rows:
            here = {s for s in r["sources"] if self.arrived.get(s, at) <= at}
            if not here or (r["start"] is not None and r["start"] > at):
                continue
            since = r["default_at"]
            rows.append(
                {
                    **r,
                    "base": r["base"] if r["base_from"] in here else None,
                    "default": r["default"] if since is not None and since <= at else None,
                }
            )
        before = after = base
        for records in sessions(rows):
            options = [self._choices(r, at) for r in records]
            found = []
            for own in product(*options):
                then = [{**r, "own": o} for r, o in zip(records, own, strict=True)]
                found.append((_moved(_per_record(then), ref), _moved(adjustments(then), ref)))
            old, new = found[0]
            if any(abs(o - old) >= 50 or abs(n - new) >= 50 for o, n in found):
                return "it is not certain which gear a session was on then"
            before, after = before + old, after + new
        return round(before / 1000, 1), round(after / 1000, 1)

    def corrected(self, item: Row) -> tuple[float | None, str | None]:
        """The distance at this last service with each session once, or the stored one and why
        it is left alone. Only a value that is the old total of that moment is changed."""
        stored, ref, at = item["last_km"], item["ref"], item["updated_at"]
        if stored is None or not self.double(ref, at):
            return stored, None
        found = self.totals(ref, at)
        if isinstance(found, str):
            return stored, found
        before, after = found
        if abs(stored - after) < SAME_KM:
            return stored, None  # right already
        if abs(stored - before) >= SAME_KM:
            return stored, (
                f"the total of that moment was {before:.1f} km, "
                f"or {after:.1f} km with each session once"
            )
        if after < 0:
            return stored, "it would go below zero"
        return after, None


def _stamped() -> Any:
    """Whether ``last_km`` is settled: ``counted_at`` names this very state of the item. The
    version before this one, which still runs during an upgrade, does not set it."""
    return gear_service.c.counted_at == gear_service.c.updated_at


def waiting(engine: Engine) -> list[Row]:
    """The maintenance items that are not corrected yet. Also before the migration, for a
    look at what an upgrade would change."""
    t = gear_service
    query = select(t.c.id, t.c.ref, t.c.what, t.c.last_km, t.c.updated_at).order_by(t.c.ref, t.c.id)
    if "counted_at" in {c["name"] for c in inspect(engine).get_columns(t.name)}:
        query = query.where(or_(t.c.counted_at.is_(None), not_(_stamped())))
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(query).mappings()]


def correct(
    engine: Engine, raw: RawStore, *, dry_run: bool = False, say: Callable[[str], None] = log.info
) -> dict[str, int]:
    """Correct the distance at the last service of every item that still has the old way of
    counting; a second run finds none. ``say`` gets a line per gear whose total is another
    one now, per service that changes and per service that is left alone, with the reason.
    ``dry_run`` writes nothing."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import workouts

    rows = workouts._group_gear(engine)
    names = {g["ref"]: g for g in workouts.gear(engine, raw, utc_now().date())["gear"]}
    totals = 0
    before, after = _per_record(rows), adjustments(rows)
    for ref in sorted({*before, *after}):
        metres = _moved(before, ref) - _moved(after, ref)
        item = names.get(ref)
        if item is None or abs(metres) < 50:  # shown with one decimal
            continue
        now = item["total_km"] or 0.0
        totals += 1
        say(f"{item['name']} ({ref}): total {now + metres / 1000:.1f} -> {now:.1f} km")
    items = waiting(engine)
    past = _Past(engine, raw, rows if items else [])
    changed = left = 0
    values: list[Row] = []
    for item in items:
        old = item["last_km"]
        new, why = past.corrected(item)
        values.append({**item, "new": new})
        name = (names.get(item["ref"]) or {}).get("name") or item["ref"]
        line = f"{name} ({item['ref']}), {item['what']}: last service at"
        if why:
            left += 1
            say(f"{line} {old:.1f} km left alone: {why}")
        elif new != old:
            changed += 1
            say(f"{line} {old:.1f} -> {new:.1f} km")
    if not dry_run and values:
        t = gear_service
        with engine.begin() as conn:
            for item in values:
                conn.execute(
                    t.update()
                    .where(
                        t.c.id == item["id"],
                        # Done again meanwhile: that is another value.
                        t.c.updated_at == item["updated_at"],
                        t.c.last_km.is_not_distinct_from(item["last_km"]),
                    )
                    .values(
                        last_km=item["new"],
                        last_km_before=item["last_km"] if item["new"] != item["last_km"] else None,
                        counted_at=item["updated_at"],
                    )
                )
    return {"totals": totals, "services": len(items), "changed": changed, "left": left}


def undo(engine: Engine, *, say: Callable[[str], None] = log.info) -> int:
    """Put back the distances ``correct`` changed, for going back to an earlier version. An
    item that had its service since keeps that one."""
    t = gear_service
    with engine.begin() as conn:
        rows = conn.execute(
            select(t).where(t.c.last_km_before.is_not(None), _stamped()).order_by(t.c.ref)
        )
        found = rows.mappings().all()
        for row in found:
            say(
                f"{row['ref']}, {row['what']}: last service at "
                f"{row['last_km']:.1f} -> {row['last_km_before']:.1f} km"
            )
            conn.execute(
                t.update()
                .where(t.c.id == row["id"])
                .values(last_km=row["last_km_before"], last_km_before=None, counted_at=None)
            )
    return len(found)
