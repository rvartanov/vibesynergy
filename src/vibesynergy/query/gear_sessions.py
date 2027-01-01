"""One gear per session (#1227): a session that two devices or services recorded is on one
bike or one pair of shoes, once.

Which records are one session is the rule of every other total (``training.second_records``).
Its gear is your own choice on either record (the latest one when they differ), else the gear a
service gave, else the sport's default. ``adjustments`` is what that adds to, or takes off,
the totals a service reports itself; those stay as the service gives them, also when it
counted both records.

Before this rule every record counted for itself, so a total could hold a session twice, and
so could the distance a maintenance item keeps from its last service. ``correct`` takes the
same distance off those, as it was on the day of that service: "since the last service" then
stays true. It does an item once (``gear_service.counted_once``) and keeps what was there
(``last_km_before``) for ``undo``."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Engine, inspect, or_, select

from vibesynergy.store.raw import RawStore
from vibesynergy.store.schema import gear_service

log = logging.getLogger(__name__)
Row = dict[str, Any]
Totals = dict[str, dict[str, Any]]


def counting_record(engine: Any, rows: list[Row]) -> dict[str, str]:
    """Per second record of a session the record that counts. ``rows``: ``group_id``,
    ``day``, ``start``, ``seconds`` and ``family``, of every activity."""
    from vibesynergy.query import training

    if not rows:
        return {}
    second = training.second_records(
        engine, min(r["day"] for r in rows), max(r["day"] for r in rows)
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


def adjustments(rows: Iterable[Row]) -> Totals:
    """What your choices and the defaults add to (or take off) each item's own totals, a
    session once. ``rows``: ``workouts._group_gear``."""
    out: Totals = {}
    for records in sessions(rows):
        own = [choice for r in records for choice in r["own"]]
        given = [r for r in records if r["base"]]
        if own:
            ref = latest(own)
        elif given:
            continue  # the service has it in its total
        else:
            ref = next((r["default"] for r in records if r["default"]), None)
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


def _too_much(rows: list[Row], at: datetime | None = None) -> dict[str, float]:
    """Metres per gear that the old way counted more than the new one. ``at``: with the
    sessions and the choices there were at that moment."""
    if at is not None:
        rows = [
            {**r, "own": [c for c in r["own"] if c[1] <= at]}
            for r in rows
            if r["start"] is None or r["start"] <= at
        ]
    before, after = _per_record(rows), adjustments(rows)
    return {
        ref: before.get(ref, {}).get("m", 0.0) - after.get(ref, {}).get("m", 0.0)
        for ref in {*before, *after}
    }


def waiting(engine: Engine) -> list[Row]:
    """The maintenance items that are not corrected yet. Also before the migration, for a
    look at what an upgrade would change."""
    t = gear_service
    query = select(t.c.id, t.c.ref, t.c.what, t.c.last_km, t.c.updated_at).order_by(t.c.ref, t.c.id)
    if "counted_once" in {c["name"] for c in inspect(engine).get_columns(t.name)}:
        query = query.where(or_(t.c.counted_once.is_(None), t.c.counted_once.is_(False)))
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(query).mappings()]


def correct(
    engine: Engine, raw: RawStore, *, dry_run: bool = False, say: Callable[[str], None] = log.info
) -> dict[str, int]:
    """Correct the distance at the last service of every item that still has the old way of
    counting; a second run finds none. ``say`` gets a line per gear whose total is another
    one now and per service. ``dry_run`` writes nothing."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import workouts

    rows = workouts._group_gear(engine)
    names = {g["ref"]: g for g in workouts.gear(engine, raw, utc_now().date())["gear"]}
    totals = 0
    for ref, metres in sorted(_too_much(rows).items()):
        item = names.get(ref)
        if item is None or abs(metres) < 50:  # shown with one decimal
            continue
        now = item["total_km"] or 0.0
        totals += 1
        say(f"{item['name']} ({ref}): total {now + metres / 1000:.1f} -> {now:.1f} km")
    items = waiting(engine)
    changed = 0
    values: list[Row] = []
    for item in items:
        old = item["last_km"]
        new = old
        if old is not None:
            extra = _too_much(rows, item["updated_at"]).get(item["ref"], 0.0)
            new = old if abs(extra) < 50 else round(old - extra / 1000, 1)
        values.append({**item, "new": new})
        if new != old:
            changed += 1
            name = (names.get(item["ref"]) or {}).get("name") or item["ref"]
            say(
                f"{name} ({item['ref']}), {item['what']}: last service at {old:.1f} -> {new:.1f} km"
            )
    if not dry_run and values:
        t = gear_service
        with engine.begin() as conn:
            for item in values:
                conn.execute(
                    t.update()
                    .where(
                        t.c.id == item["id"],
                        # Done again or corrected meanwhile: that one is right already.
                        or_(t.c.counted_once.is_(None), t.c.counted_once.is_(False)),
                        t.c.last_km.is_not_distinct_from(item["last_km"]),
                    )
                    .values(
                        last_km=item["new"],
                        last_km_before=item["last_km"] if item["new"] != item["last_km"] else None,
                        counted_once=True,
                    )
                )
    return {"totals": totals, "services": len(items), "changed": changed}


def undo(engine: Engine, *, say: Callable[[str], None] = log.info) -> int:
    """Put back the distances ``correct`` changed, for going back to an earlier version. An
    item that had its service since keeps that one."""
    t = gear_service
    with engine.begin() as conn:
        rows = conn.execute(select(t).where(t.c.last_km_before.is_not(None)).order_by(t.c.ref))
        found = rows.mappings().all()
        for row in found:
            say(
                f"{row['ref']}, {row['what']}: last service at "
                f"{row['last_km']:.1f} -> {row['last_km_before']:.1f} km"
            )
            conn.execute(
                t.update()
                .where(t.c.id == row["id"])
                .values(last_km=row["last_km_before"], last_km_before=None, counted_once=None)
            )
    return len(found)
