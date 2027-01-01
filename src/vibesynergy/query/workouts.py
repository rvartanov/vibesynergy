"""Looking inside and across activities: intervals (laps as work and recovery), comparing
activities side by side, gear with its mileage (from Strava, which counts per bike and shoe),
and the Garmin strength-exercise catalog your synced sessions actually use."""

from __future__ import annotations

import hashlib
import statistics
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from functools import cache
from importlib.metadata import version
from typing import Any

from sqlalchemy import Engine, func, select

from vibesynergy.core import localisation
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import gear_cache, gear_sessions, views
from vibesynergy.query.units import presentation
from vibesynergy.store.parquet import ParquetStore
from vibesynergy.store.raw import RawStore
from vibesynergy.store.schema import (
    activity,
    activity_gear,
    activity_gear_extra,
    activity_unified,
    gear_default,
    gear_service,
    gear_setting,
)

STEADY_SPREAD = 0.15  # laps within 15% of each other: a steady session, not intervals
SHOE_REPLACE_KM = (600, 800)  # the usual range to replace running shoes
COMPARE_FIELDS = (
    "local_date",
    "sport",
    "name",
    "moving_s",
    "elapsed_s",
    "distance_m",
    "ascent_m",
    "avg_speed",
    "avg_hr",
    "max_hr",
    "avg_power",
    "norm_power",
    "training_load",
    "calories",
)


# Intervals --------------------------------------------------------------------------------


def intervals(engine: Engine, parquet: ParquetStore, activity_id: str) -> dict[str, Any]:
    detail = views.activity_detail(engine, parquet, activity_id)
    laps = []
    for number, lap in enumerate(detail["laps"], start=1):
        seconds = lap.get("moving_s") or lap.get("elapsed_s") or 0
        distance = lap.get("distance_m") or 0
        speed = lap.get("avg_speed") or (distance / seconds if seconds and distance else None)
        laps.append(
            {
                "lap": number,  # sources count laps from 0 or from 1
                "seconds": round(seconds, 1),
                "distance_m": round(distance, 1) if distance else None,
                "speed": round(speed, 3) if speed else None,
                "avg_hr": lap.get("avg_hr"),
                "avg_power": lap.get("avg_power"),
                "sport_units": presentation(
                    detail["activity"]["sport"],
                    {"avg_speed": speed, "avg_power": lap.get("avg_power")},
                ),
            }
        )
    basis = "avg_power" if sum(1 for lap in laps if lap["avg_power"]) >= len(laps) / 2 else "speed"
    values = [lap[basis] for lap in laps if lap[basis]]
    if len(values) < 2:
        return {"activity": detail["activity"]["group_id"], "laps": laps, "basis": None}
    median, top = statistics.median(values), max(values)
    steady = (top - min(values)) / median < STEADY_SPREAD if median else True
    threshold = (median + top) / 2
    for lap in laps:
        v = lap[basis]
        lap["kind"] = "steady" if steady else "work" if v and v >= threshold else "recovery"
    work = [lap for lap in laps if lap["kind"] == "work"]
    rest = [lap for lap in laps if lap["kind"] == "recovery"]
    return {
        "activity": detail["activity"]["group_id"],
        "sport": detail["activity"]["sport"],
        "basis": "power" if basis == "avg_power" else "speed",
        "structure": "steady" if steady else f"{len(work)} work intervals",
        "laps": laps,
        "work": _summary(work, basis, detail["activity"]["sport"]),
        "recovery": _summary(rest, basis, detail["activity"]["sport"]),
        "fade_pct": _fade(work, basis),
    }


def _summary(laps: list[dict], basis: str, sport: str) -> dict[str, Any] | None:
    if not laps:
        return None
    seconds = sum(lap["seconds"] for lap in laps)

    def weighted(key: str) -> float | None:
        pairs = [(lap[key], lap["seconds"]) for lap in laps if lap[key]]
        total = sum(s for _, s in pairs)
        return round(sum(v * s for v, s in pairs) / total, 2) if total else None

    result = {
        "count": len(laps),
        "seconds": round(seconds, 1),
        "avg_speed": weighted("speed"),
        "avg_hr": weighted("avg_hr"),
        "avg_power": weighted("avg_power"),
    }
    result["sport_units"] = presentation(sport, result)
    return result


def _fade(work: list[dict], basis: str) -> float | None:
    """Last work interval against the first, in percent (negative: slower / weaker)."""
    if len(work) < 2 or not work[0][basis] or not work[-1][basis]:
        return None
    return round(100 * (work[-1][basis] - work[0][basis]) / work[0][basis], 1)


# Compare ----------------------------------------------------------------------------------


def compare(engine: Engine, parquet: ParquetStore, ids: list[str]) -> dict[str, Any]:
    if not 2 <= len(ids) <= 5:
        raise ValueError("compare 2 to 5 activities")
    rows = []
    for activity_id in ids:
        a = views.activity_detail(engine, parquet, activity_id)["activity"]
        rows.append(
            {
                "id": a["group_id"],
                **{k: a.get(k) for k in COMPARE_FIELDS},
                "sport_units": a["sport_units"],
            }
        )
    first = rows[0]
    for row in rows[1:]:
        row["vs_first"] = {
            k: round(row[k] - first[k], 3)
            for k in COMPARE_FIELDS
            if isinstance(row.get(k), int | float) and isinstance(first.get(k), int | float)
        }
    return {"activities": rows, "note": "vs_first: difference with the first activity listed."}


# Gear -------------------------------------------------------------------------------------

# Gear identity is namespaced per source ("strava:g1", not "g1") so a future second source
# can never collide with or silently merge into an existing physical-item record (V-C6).
# Garmin also collects its own gear snapshot (datasets.py "gear") and per-activity gear use
# (mappers.py "gear_ids"), but Garmin's own list is empty for the athlete and its item field names
# (brand/model/retired) are unverified against real data; only presence/freshness is reported
# here until that is checked against a real account. Activity gear is cited by source id
# (`garmin:<uuid>`) without distance or model. Reconciling the same physical item across
# sources needs an explicit link, never an automatic name/model match.
GARMIN_GEAR_DATASET = "gear"
GARMIN_ACTIVITIES_DATASET = "activities"


def _snapshot(
    raw: RawStore, source: str, dataset: str, *, fallback: bool = False
) -> tuple[dict[str, Any] | None, Any]:
    """Current raw snapshot and the archive record that holds its content hash."""
    raw_id = raw.current_id(source, dataset, "current")
    if raw_id is None and fallback:
        raw_id = next(iter(raw.current_ids(source, dataset)), None)
    if not raw_id:
        return None, None
    try:
        record = raw.load(raw_id)
    except (OSError, ValueError, AttributeError):
        return None, None
    return {
        "source": source,
        "dataset": dataset,
        "raw_item_id": record.id,
        "sha256": record.sha256,
    }, record


def _dataset_freshness(engine: Engine, source: str, dataset: str) -> dict[str, Any]:
    """Collection status for one dataset, from the shared sync-status query."""
    status = views.sync_status(engine, source, datasets={(source, dataset)})
    row = next(iter(status["datasets"]), None)
    if row is None:
        return {"source": source, "dataset": dataset, "state": "missing", "collected_at": None}
    return {
        "source": source,
        "dataset": dataset,
        "state": row["processing"]["state"],
        "collected_at": row["processing"]["last_received_at"],
    }


def _source_freshness(engine: Engine, raw: RawStore, source: str, dataset: str) -> dict[str, Any]:
    """Collection state/freshness for one raw dataset, reusing the shared sync-status query."""
    fresh = _dataset_freshness(engine, source, dataset)
    out: dict[str, Any] = {
        "state": fresh["state"],
        "collected_at": fresh["collected_at"],
        "item_count": None,
        "reference": None,
    }
    reference, record = _snapshot(raw, source, dataset)
    out["reference"] = reference
    payload = None
    if record is not None:
        try:
            payload = record.json()
        except (OSError, ValueError, AttributeError):
            payload = None  # still cite the snapshot; its fields are not readable
    if isinstance(payload, dict) and isinstance(payload.get("gear"), list):
        out["item_count"] = len(payload["gear"])
    return out


def _activity_gear(engine: Engine) -> list[dict[str, Any]]:
    """Garmin gear cited on activities, by uuid only. No distance, brand or model. Kept
    until the activities change (``gear_cache``)."""
    kept = gear_cache.cached(engine, "activity_gear", lambda: _read_activity_gear(engine))
    return [dict(entry) for entry in kept]


def _read_activity_gear(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(activity.c.local_date, activity.c.extra).where(
                activity.c.source == "garmin",
                func.json_extract(activity.c.extra, "$.gear_ids").is_not(None),
            )
        ).all()
    seen: dict[str, dict[str, Any]] = {}
    for local_day, extra in rows:
        ids = (extra or {}).get("gear_ids")
        if not isinstance(ids, list):
            continue
        unique = {str(item).strip() for item in ids if item and str(item).strip()}
        for gid in unique:
            entry = seen.get(gid)
            if entry is None:
                entry = seen[gid] = {
                    "id": gid,
                    "ref": f"garmin:{gid}",
                    "source": "garmin",
                    "sessions": 0,
                    "first_seen": None,
                    "last_seen": None,
                }
            entry["sessions"] += 1
            day = str(local_day)
            entry["first_seen"] = min(entry["first_seen"] or day, day)
            entry["last_seen"] = max(entry["last_seen"] or day, day)
    return sorted(seen.values(), key=lambda e: (-e["sessions"], e["ref"]))


def _gear_distance(*kilometres: float) -> str:
    loc = localisation.configured()
    if loc is None:
        return "-".join(f"{km:.0f}" for km in kilometres) + " km"
    values = (localisation.distance_value(km * 1000, loc) for km in kilometres)
    return "-".join(localisation.number(value, loc=loc) for value in values) + f" {loc.distance}"


def gear(engine: Engine, raw: RawStore, today: date) -> dict[str, Any]:
    """Bikes and shoes from Strava with Strava's total distance, how much VibeSynergy saw them
    used (count, distance, last use), and shoe replacement warnings. Garmin's own gear
    collection is reported for freshness/reconciliation only (see module notes above)."""
    reference, record = _snapshot(raw, "strava", "gear", fallback=True)
    try:
        items = record.json() if record is not None else {}
    except (OSError, ValueError):
        items = {}  # an unreadable snapshot is still cited, but lists no gear
    if not isinstance(items, dict):
        items = {}
    gear_id = func.json_extract(activity.c.extra, "$.gear_id")
    with engine.connect() as conn:
        usage = {
            gid: (count, distance, last)
            for gid, count, distance, last in conn.execute(
                select(
                    gear_id,
                    func.count(),
                    func.sum(activity.c.distance_m),
                    func.max(activity.c.local_date),
                )
                .where(activity.c.source == "strava", gear_id.is_not(None))
                .group_by(gear_id)
            )
        }
        recent = {
            gid
            for (gid,) in conn.execute(
                select(gear_id).where(
                    activity.c.source == "strava",
                    activity.c.local_date >= today - timedelta(days=30),
                    gear_id.is_not(None),
                )
            )
        }
    settings = gear_settings(engine)
    services = gear_services(engine, today)
    adjust = _adjustments(engine)
    out = []
    for gid, g in items.items():
        if not isinstance(g, dict):
            continue
        kind = (
            "shoes" if str(gid).startswith("g") else "bike" if str(gid).startswith("b") else "other"
        )
        count, seen_m, last = usage.get(gid, (0, 0, None))
        # Your own changes per activity and the defaults per sport count at once.
        moved = adjust.get(f"strava:{gid}")
        if moved:
            count += moved["count"]
            seen_m = (seen_m or 0) + moved["m"]
            last = max(filter(None, (str(last) if last else None, moved["last"])), default=None)
        km = round(((g.get("distance") or 0) + (moved["m"] if moved else 0)) / 1000, 1)
        entry = {
            "id": gid,
            "ref": f"strava:{gid}",
            "source": "strava",
            "name": g.get("nickname") or g.get("name"),
            "brand": g.get("brand_name"),
            "model": g.get("model_name"),
            "kind": kind,
            "total_km": km,
            "retired": bool(g.get("retired")),
            "primary": bool(g.get("primary")),
            "activities_seen": count,
            "km_seen": round((seen_m or 0) / 1000, 1),
            "last_used": str(last) if last else None,
            "used_last_30_days": gid in recent
            or bool(moved and moved["last"] and moved["last"] >= str(today - timedelta(days=30))),
        }
        own = settings.get(entry["ref"], {})
        entry["status"] = own.get("status") or ("retired" if entry["retired"] else "active")
        entry["retired"] = entry["status"] == "retired"
        entry["life_km"] = own.get("life_km") or (SHOE_REPLACE_KM[1] if kind == "shoes" else None)
        entry["note"] = own.get("note")
        entry["services"] = [
            {**svc, **_service_status(svc, km, today)} for svc in services.get(entry["ref"], [])
        ]
        life = own.get("life_km")
        if entry["status"] == "active" and life:
            # Your own limit: a warning from 90% of it on.
            if km >= life:
                entry["warning"] = (
                    f"{_gear_distance(km)}: past your limit of {_gear_distance(life)}"
                )
                entry["warning_level"] = "past"
            elif km >= 0.9 * life:
                entry["warning"] = (
                    f"{_gear_distance(km)}: close to your limit of {_gear_distance(life)}"
                )
                entry["warning_level"] = "near"
        elif kind == "shoes" and entry["status"] == "active" and km >= SHOE_REPLACE_KM[0]:
            span = _gear_distance(*SHOE_REPLACE_KM)
            entry["warning"] = (
                f"{_gear_distance(km)}: past the usual {span} for running shoes"
                if km >= SHOE_REPLACE_KM[1]
                else f"{_gear_distance(km)}: in the usual {span} replacement range"
            )
            entry["warning_level"] = "past" if km >= SHOE_REPLACE_KM[1] else "near"
        out.append(entry)
    out.extend(_own_gear(engine, settings, adjust, today))
    out.sort(key=lambda e: (e["retired"], e["kind"], -(e["total_km"] or 0)))
    garmin = _source_freshness(engine, raw, "garmin", GARMIN_GEAR_DATASET)
    references = [item for item in (reference, garmin["reference"]) if item]
    return {
        "gear": out,
        "defaults": gear_defaults(engine),
        "sports": _recent_sports(engine, today),
        "activity_gear": _activity_gear(engine),
        "references": references,
        "other_sources": {"garmin": garmin},
        "note": "Totals are Strava's (they include activities before VibeSynergy); 'seen' counts "
        "the Strava activities VibeSynergy has with that gear. Gear you set on an activity or as a "
        "sport's default is added to (or taken off) both. Garmin also collects its own gear "
        "list ('other_sources'); it is not merged in until its item fields are verified against "
        "a real Garmin gear list. 'activity_gear' cites Garmin gear ids used on activities, "
        "without distance or model. 'references' cites the raw snapshots those lists came from; "
        "an unchanged snapshot keeps the same content hash.",
    }


GEAR_STATUSES = ("active", "spare", "retired")


def _own_gear(
    engine: Engine, settings: dict[str, dict[str, Any]], adjust: dict[str, dict[str, Any]], today
) -> list[dict[str, Any]]:
    """Gear of your own (#114): a pull buoy, a wetsuit. No km total of its own; how often
    you linked it and when last."""
    from vibesynergy.query import gear_map

    used: dict[str, dict[str, Any]] = {}
    extras = group_extras(engine)
    for records in gear_sessions.sessions(_group_gear(engine)) if extras else []:
        # A session recorded twice used it once.
        for ref in {ref for r in records for ref in extras.get(r["group_id"], [])}:
            entry = used.setdefault(ref, {"count": 0, "last": None})
            entry["count"] += 1
            entry["last"] = max(filter(None, (entry["last"], records[0]["date"])))
    out = []
    for item in gear_map.own_items(engine):
        ref = item["ref"]
        main = adjust.get(ref) or {"count": 0, "m": 0.0, "last": None}
        extra = used.get(ref) or {"count": 0, "last": None}
        last = max(filter(None, (main["last"], extra["last"])), default=None)
        own = settings.get(ref, {})
        status = own.get("status") or "active"
        out.append(
            {
                "id": ref.split(":", 1)[1],
                "ref": ref,
                "source": "vs",
                "name": item["name"],
                "brand": None,
                "model": None,
                "kind": item["kind"],
                "total_km": round(main["m"] / 1000, 1) if main["m"] else None,
                "retired": status == "retired",
                "primary": False,
                "activities_seen": main["count"] + extra["count"],
                "km_seen": round(main["m"] / 1000, 1),
                "last_used": last,
                "used_last_30_days": bool(last and last >= str(today - timedelta(days=30))),
                "status": status,
                "life_km": own.get("life_km"),
                "note": own.get("note"),
                "services": [],
            }
        )
    return out


def group_extras(engine: Engine) -> dict[str, list[str]]:
    """Per activity group the extra gear linked to it (swim gear and the like, #114)."""
    with engine.connect() as conn:
        rows = conn.execute(select(activity_gear_extra.c.source_ref, activity_gear_extra.c.ref))
        extras: dict[str, set[str]] = {}
        for source_ref, ref in rows:
            extras.setdefault(source_ref, set()).add(ref)
        if not extras:
            return {}
        groups = conn.execute(select(activity_unified.c.group_id, activity_unified.c.sources))
        out: dict[str, list[str]] = {}
        for group_id, sources in groups:
            found = set().union(*(extras.get(s, set()) for s in sources or []))
            if found:
                out[group_id] = sorted(found)
    return out


def _group_gear(engine: Engine) -> list[dict[str, Any]]:
    """Per activity: the gear its source gave it, and the gear it has: yours
    first, then the source's, then the sport's default from its start date on. ``session``
    is the record that counts when it was recorded twice (``gear_sessions``), else itself.
    Kept until the activities or the gear choices change (``gear_cache``)."""
    kept = gear_cache.cached(engine, "group_gear", lambda: _read_group_gear(engine))
    return [dict(row) for row in kept]


def _read_group_gear(engine: Engine) -> list[dict[str, Any]]:
    from vibesynergy.query.plan import family

    gear_id = func.json_extract(activity.c.extra, "$.gear_id")
    with engine.connect() as conn:
        source_gear = {
            f"strava:{sid}": f"strava:{gid}"
            for sid, gid in conn.execute(
                select(activity.c.source_id, gear_id).where(
                    activity.c.source == "strava", gear_id.is_not(None)
                )
            )
        }
        own = {r.source_ref: (r.ref, r.updated_at) for r in conn.execute(select(activity_gear))}
        defaults = {r.sport: r for r in conn.execute(select(gear_default))}
        groups = conn.execute(
            select(
                activity_unified.c.group_id,
                activity_unified.c.sport,
                activity_unified.c.local_date,
                activity_unified.c.distance_m,
                activity_unified.c.sources,
                activity_unified.c.start_utc,
                func.coalesce(
                    func.nullif(activity_unified.c.moving_s, 0), activity_unified.c.elapsed_s
                ),
            )
        ).all()
    counts = gear_sessions.counting_record(
        engine,
        [
            {"group_id": g[0], "family": family(g[1]), "day": g[2], "start": g[5], "seconds": g[6]}
            for g in groups
        ],
    )
    out = []
    for group_id, sport, day, distance, sources, start, _seconds in groups:
        sources = sources or []
        base_from = next((s for s in sources if s in source_gear), None)
        base = source_gear[base_from] if base_from else None
        mine = [own[s] for s in sources if s in own]
        default = defaults.get(sport)
        usual = default.ref if default is not None and day >= default.since else None
        if mine:
            ref, how = gear_sessions.latest(mine), "own"
        elif base:
            ref, how = base, "source"
        elif usual:
            ref, how = usual, "default"
        else:
            ref, how = None, None
        out.append(
            {
                "group_id": group_id,
                "sources": sources,
                "sport": sport,
                "date": str(day),
                "m": distance or 0,
                "base": base,
                "base_from": base_from,
                "ref": ref,
                "how": how,
                "own": mine,
                "default": usual,
                "default_at": default.updated_at if default is not None else None,
                "start": start,
                "session": counts.get(group_id, group_id),
            }
        )
    return out


def _adjustments(engine: Engine) -> dict[str, dict[str, Any]]:
    """What your own gear choices add to (or take off) each item's totals, a session once."""
    return gear_sessions.adjustments(_group_gear(engine))


def counted_gear(engine: Engine, group_id: str) -> tuple[str | None, str | None]:
    """The gear this activity counts on and how it got it. Of a session that was recorded
    twice that can be the gear of the other record (``gear_sessions``)."""
    rows = _group_gear(engine)
    row = next((r for r in rows if r["group_id"] == group_id), None)
    if row is None:
        return None, None
    session = [r for r in rows if r["session"] == row["session"]]
    return gear_sessions.counted(session).get(group_id, (row["ref"], row["how"]))


def activity_gear_of(
    engine: Engine, raw: RawStore, activity_id: str, today: date
) -> dict[str, Any]:
    """The gear of one activity, how it got it (source, own, default) and what you can pick."""
    group_id = views.resolve_activity(engine, activity_id)
    ref, how = counted_gear(engine, group_id)
    items = gear(engine, raw, today)["gear"]
    return {
        "ref": ref,
        "how": how,
        "options": [
            {"ref": g["ref"], "name": g["name"], "kind": g["kind"]}
            for g in items
            if g["status"] != "retired" or g["ref"] == ref
        ],
    }


NO_GEAR = "none"


def set_activity_gear(engine: Engine, activity_id: str, ref: str | None) -> dict[str, Any]:
    """Set the gear of one activity. ``None`` goes back to the source's (or the
    default); ``"none"`` means no gear. It counts in the totals at once."""
    if ref is not None and (not isinstance(ref, str) or not ref.strip() or len(ref) > 100):
        raise ValueError("ref is a gear ref, 'none' or null")
    group_id = views.resolve_activity(engine, activity_id)
    with engine.begin() as conn:
        sources = conn.execute(
            select(activity_unified.c.sources).where(activity_unified.c.group_id == group_id)
        ).scalar_one()
        conn.execute(activity_gear.delete().where(activity_gear.c.source_ref.in_(sources)))
        if ref is not None:
            now = utc_now()
            conn.execute(
                activity_gear.insert(),
                [
                    {"source_ref": s, "ref": None if ref == NO_GEAR else ref, "updated_at": now}
                    for s in sources
                ],
            )
    return {"id": group_id, "ref": ref}


def _recent_sports(engine: Engine, today: date) -> list[str]:
    """Sports with distance in the last year: the ones a default gear makes sense for."""
    with engine.connect() as conn:
        return list(
            conn.execute(
                select(activity_unified.c.sport)
                .where(
                    activity_unified.c.local_date >= today - timedelta(days=365),
                    activity_unified.c.distance_m > 0,
                )
                .group_by(activity_unified.c.sport)
                .order_by(func.count().desc())
            ).scalars()
        )


def gear_defaults(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(select(gear_default).order_by(gear_default.c.sport)).mappings().all()
    return [{"sport": r["sport"], "ref": r["ref"], "since": str(r["since"])} for r in rows]


def set_gear_default(engine: Engine, sport: str, ref: str | None, today: date) -> dict[str, Any]:
    """Default gear for a sport, for its activities from today on without gear.
    ``None`` removes it."""
    if not isinstance(sport, str) or not sport.strip() or len(sport) > 60:
        raise ValueError("sport is required")
    with engine.begin() as conn:
        conn.execute(gear_default.delete().where(gear_default.c.sport == sport))
        if ref:
            conn.execute(
                gear_default.insert().values(
                    sport=sport, ref=ref, since=today, updated_at=utc_now()
                )
            )
    return {"sport": sport, "ref": ref, "since": str(today) if ref else None}


def gear_services(engine: Engine, today: date) -> dict[str, list[dict[str, Any]]]:
    with engine.connect() as conn:
        t = gear_service  # by column, so a look before an upgrade can read it too
        columns = (t.c.id, t.c.ref, t.c.what, t.c.every_km, t.c.every_days, t.c.last_km)
        rows = conn.execute(select(*columns, t.c.last_done).order_by(t.c.what)).mappings().all()
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        item = {k: row[k] for k in ("id", "what", "every_km", "every_days", "last_km")}
        item["last_done"] = row["last_done"].isoformat() if row["last_done"] else None
        out.setdefault(row["ref"], []).append(item)
    return out


def _service_status(svc: dict[str, Any], km: float, today: date) -> dict[str, Any]:
    """How far a service is: by km (from the km at the last one) and/or by days. "due" at
    100%, "soon" from 90%; the larger of the two counts."""
    shares = []
    if svc.get("every_km") and svc.get("last_km") is not None:
        shares.append((km - svc["last_km"]) / svc["every_km"])
    if svc.get("every_days") and svc.get("last_done"):
        shares.append((today - date.fromisoformat(svc["last_done"])).days / svc["every_days"])
    share = max(shares) if shares else None
    state = None if share is None else "due" if share >= 1 else "soon" if share >= 0.9 else "ok"
    return {"share": round(share, 2) if share is not None else None, "state": state}


def add_service(
    engine: Engine,
    ref: str,
    what: str,
    *,
    every_km: float | None,
    every_days: int | None,
    raw: RawStore,
    today: date,
) -> str:
    """A maintenance item for one gear item, counted from its total now."""
    what = (what or "").strip()
    if not what or len(what) > 80:
        raise ValueError("say what the maintenance is (at most 80 characters)")
    if not every_km and not every_days:
        raise ValueError("give a distance or a number of days")
    if every_km is not None and not 0 < every_km < 100_000:
        raise ValueError("every_km must be between 0 and 100000")
    if every_days is not None and not 0 < every_days < 3660:
        raise ValueError("every_days must be between 1 and 3659")
    import secrets

    service_id = "svc_" + secrets.token_hex(6)
    total, now = _total_km(engine, raw, ref, today), utc_now()
    with engine.begin() as conn:
        conn.execute(
            gear_service.insert().values(
                id=service_id,
                ref=ref,
                what=what,
                every_km=every_km,
                every_days=every_days,
                last_done=today,
                last_km=total,
                counted_at=now,
                updated_at=now,
            )
        )
    return service_id


def _total_km(engine: Engine, raw: RawStore, ref: str, today: date) -> float | None:
    """The gear's total of this moment: what a service is counted from. An open page can hold
    an older one."""
    items = gear(engine, raw, today)["gear"]
    return next((g["total_km"] for g in items if g["ref"] == ref), None)


def service_done(engine: Engine, service_id: str, *, raw: RawStore, today: date) -> None:
    """The maintenance was done today, at the gear's total of this moment."""
    with engine.connect() as conn:
        ref = conn.scalar(select(gear_service.c.ref).where(gear_service.c.id == service_id))
    if ref is None:
        raise ValueError("no such maintenance item")
    total, now = _total_km(engine, raw, ref, today), utc_now()
    with engine.begin() as conn:
        found = conn.execute(
            gear_service.update()
            .where(gear_service.c.id == service_id)
            .values(
                last_done=today,
                last_km=total,
                last_km_before=None,
                counted_at=now,
                updated_at=now,
            )
        )
    if found.rowcount != 1:
        raise ValueError("no such maintenance item")


def remove_service(engine: Engine, service_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(gear_service.delete().where(gear_service.c.id == service_id))


def gear_settings(engine: Engine) -> dict[str, dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(select(gear_setting)).mappings().all()
    return {row["ref"]: dict(row) for row in rows}


def set_gear(
    engine: Engine,
    ref: str,
    *,
    status: str | None = None,
    life_km: float | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Your own settings for one gear item. None clears a field; edits save as they are."""
    if not isinstance(ref, str) or not ref.strip() or len(ref) > 100:
        raise ValueError("ref is required")
    if status is not None and status not in GEAR_STATUSES:
        raise ValueError(f"status must be one of {', '.join(GEAR_STATUSES)}")
    if life_km is not None and not 0 < life_km < 100_000:
        raise ValueError("life_km must be between 0 and 100000")
    if note is not None and len(note) > 1000:
        raise ValueError("note is at most 1000 characters")
    values = {
        "status": status,
        "life_km": life_km,
        "note": (note or "").strip() or None,
        "updated_at": utc_now(),
    }
    with engine.begin() as conn:
        found = conn.execute(select(gear_setting.c.ref).where(gear_setting.c.ref == ref)).first()
        if found:
            conn.execute(gear_setting.update().where(gear_setting.c.ref == ref).values(**values))
        else:
            conn.execute(gear_setting.insert().values(ref=ref, **values))
    return {"ref": ref, **values, "updated_at": values["updated_at"].isoformat()}


# Exercises ----------------------------------------------------------------------------------


def _humanize(code: str) -> str:
    """A readable fallback for a FIT enum value Garmin's own catalog does not name."""
    return code.replace("_", " ").strip().lower().capitalize()


def _exercise_identity(category: Any, name: Any) -> tuple[str, str | None] | None:
    """The one normalised category/variant pair used by history, coaching and validation."""
    text = str(category or "").strip()
    if not text:
        return None
    variant = str(name or "").strip()
    return text, variant or None


def _exercise_ref(category: str, name: str | None) -> str:
    return f"garmin:exercise:{category}" + (f"/{name}" if name else "")


def _index_exercise_rows(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[dict[tuple[str, str], str], int, str]:
    """One row per category/variant. A repeated pair (the picker 'Recent' block) is dropped."""
    labels: dict[tuple[str, str], str] = {}
    duplicates = 0
    for entry in rows:
        key = (str(entry["category"]), str(entry["exercise"]))
        if key in labels:
            duplicates += 1
            continue
        labels[key] = str(entry["name"])
    fingerprint = hashlib.sha256(
        "\n".join(f"{cat}\t{ex}\t{labels[(cat, ex)]}" for cat, ex in sorted(labels)).encode()
    ).hexdigest()
    return labels, duplicates, fingerprint


def _load_catalog() -> tuple[dict[tuple[str, str], str], dict[str, Any]]:
    """Labels plus the catalog reference. Repeated category/variant rows collapse. Read
    once per process (the catalog is the installed package's); the reference is a copy."""
    labels, reference = _catalog()
    return labels, dict(reference)


@cache
def _catalog() -> tuple[dict[tuple[str, str], str], dict[str, Any]]:
    from garminconnect.exercises import CATEGORIES, EXERCISES

    labels, duplicates, fingerprint = _index_exercise_rows(EXERCISES)
    try:
        package_version = version("garminconnect")
    except Exception:  # pragma: no cover - package metadata should always resolve
        package_version = "unknown"
    return labels, {
        "source": "garmin connect workout-editor catalog",
        "package": "garminconnect",
        "package_version": package_version,
        "categories": len(CATEGORIES),
        "known_variants": len(labels),
        "duplicate_rows": duplicates,
        "fingerprint": fingerprint,
    }


def exercises(engine: Engine) -> dict[str, Any]:
    """The Garmin strength-exercise identity (category + specific variant) your synced
    sessions used, matched against Garmin's own workout-editor catalog (bundled with the
    ``garminconnect`` dependency). The same ``category``/``name`` pairs Garmin validates when
    writing a strength workout step, so coaching and workout validation refer
    to one shared identity rather than re-deriving it."""
    labels, catalog = _load_catalog()
    with engine.connect() as conn:
        rows = conn.execute(
            select(activity.c.local_date, activity.c.extra).where(
                activity.c.source == "garmin",
                func.json_extract(activity.c.extra, "$.exercises").is_not(None),
            )
        ).all()
    seen: dict[tuple[str, str | None], dict[str, Any]] = {}
    for local_day, extra in rows:
        counted: set[tuple[str, str | None]] = set()
        for item in (extra or {}).get("exercises") or []:
            key = (
                _exercise_identity(item.get("category"), item.get("name"))
                if isinstance(item, dict)
                else None
            )
            if key is None or key in counted:
                continue
            counted.add(key)
            entry = seen.get(key)
            if entry is None:
                label = labels.get((key[0], key[1] or ""))
                entry = seen[key] = {
                    "ref": _exercise_ref(key[0], key[1]),
                    "category": key[0],
                    "name": key[1],
                    "label": label or _humanize(key[1] or key[0]),
                    "known": label is not None,
                    "sessions": 0,
                    "first_seen": None,
                    "last_seen": None,
                }
            entry["sessions"] += 1
            day = str(local_day)
            entry["first_seen"] = min(entry["first_seen"] or day, day)
            entry["last_seen"] = max(entry["last_seen"] or day, day)
    from vibesynergy.query import exercise_library

    library = exercise_library.load(engine)
    for entry in seen.values():
        # The exercise library's entry for this exercise (#300), or None.
        code = f"{entry['category']}/{entry['name']}" if entry["name"] else entry["category"]
        entry["library"] = exercise_library.resolve(library, code)
    catalogue = sorted(seen.values(), key=lambda e: (-e["sessions"], e["label"]))
    return {
        "exercises": catalogue,
        "library": exercise_library.index(library),
        "catalog": catalog,
        "freshness": _dataset_freshness(engine, "garmin", GARMIN_ACTIVITIES_DATASET),
        "note": "'known' marks a category/variant Garmin's own catalog names; others are shown "
        "with Garmin's own enum turned into readable text. Counts are strength sessions synced "
        "from Garmin, not sets or weight. 'freshness' is the Garmin activities collection. "
        "'catalog.fingerprint' changes only when a unique category/variant row changes. "
        "'library' lists the exercise library (id, category, name); an exercise's 'library' "
        "is its entry's id, explained in full by vibesynergy_exercises with exercise=<id>.",
    }
