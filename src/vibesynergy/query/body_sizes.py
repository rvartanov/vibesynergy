"""Girths (cm) and skinfolds (mm) the athlete measures and types in (#955).

One entry is one time of measuring: a day and any of the places in ``SITES``. It is stored like
a weigh-in by hand (``manual_entries``): one ``body_measurement`` row per place with the entry's
id, and the day's value per place. Undo and delete are ``manual_entries.remove``.

Skinfolds are read as their sum in millimetres, never as a body fat percentage: the sum follows
body fat well, while the equations to a percentage are far off for one person. A sum is only
compared with an earlier one of the same places. Nothing here judges a value or sets a target.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.model import BodyMeasurement, DailyMetric, Record
from vibesynergy.query import manual_entries
from vibesynergy.store.schema import body_measurement

GIRTH = "body.girth."
SKINFOLD = "body.skinfold."
# The places, in the order they are shown. ``usual`` ones are in the form without asking.
GIRTHS = ("waist", "thigh", "hip", "chest", "upper_arm", "calf")
SKINFOLDS = (
    "triceps",
    "subscapular",
    "abdominal",
    "front_thigh",
    "biceps",
    "iliac_crest",
    "supraspinale",
    "medial_calf",
)
USUAL = frozenset(
    {GIRTH + s for s in ("waist", "thigh")}
    | {SKINFOLD + s for s in ("triceps", "subscapular", "abdominal", "front_thigh")}
)
SITES = (*(GIRTH + s for s in GIRTHS), *(SKINFOLD + s for s in SKINFOLDS))
GIRTH_CM = (5.0, 300.0)
SKINFOLD_MM = (1.0, 120.0)


def unit(metric: str) -> str:
    return "mm" if metric.startswith(SKINFOLD) else "cm"


def _checked(values: Mapping[str, Any]) -> dict[str, float]:
    """The filled-in places with their number; an empty field is a place not measured."""
    unknown = set(values) - set(SITES)
    if unknown:
        raise ValueError(f"unknown place: {', '.join(sorted(unknown))}")
    out = {}
    for metric in SITES:
        value = values.get(metric)
        if value is None or not str(value).strip():
            continue
        limits = SKINFOLD_MM if metric.startswith(SKINFOLD) else GIRTH_CM
        name = metric.rsplit(".", 1)[1].replace("_", " ")
        out[metric] = round(manual_entries._number(value, name, *limits), 2)
    if not out:
        raise ValueError("fill in at least one place")
    return out


def save(
    rt: Any,
    *,
    day: str,
    clock: str | None,
    values: Mapping[str, Any],
    entry_id: str | None = None,
) -> dict[str, Any]:
    """Store one time of measuring, or with ``entry_id`` replace what that entry says. The
    answer of a change has ``before``: saving that again takes the change back."""
    checked = _checked(values)
    before = _entry(rt.engine, entry_id) if entry_id else None
    if entry_id and before is None:
        raise ValueError("this measurement is not there any more")
    when, local_day, _ = manual_entries._moment(rt.settings, day, clock)
    extra = {"manual": True, "local_date": local_day.isoformat(), "time": clock or None}
    ident = entry_id or manual_entries._new_id()
    records: list[Record] = []
    for metric, value in checked.items():
        records.append(BodyMeasurement(ident, when, metric, value, unit(metric), extra))
        records.append(DailyMetric(local_day, metric, value, unit(metric)))
    payload = {"date": day, "time": clock, "values": checked}
    manual_entries._store(
        rt, ident, "sizes", payload, records, replaces=frozenset(before["values"]) if before else ()
    )
    saved: dict[str, Any] = {"id": ident, "kind": "sizes", "date": local_day.isoformat()}
    saved |= {"time": clock or None, "values": checked}
    return {**saved, "before": before} if before else saved


def remove(rt: Any, entry_id: str) -> dict[str, Any]:
    """Delete one entry; ``before`` is what it said, to put it back."""
    before = _entry(rt.engine, entry_id)
    if before is None:
        raise ValueError("this measurement is not there any more")
    return {"removed": manual_entries.remove(rt, entry_id), "before": before}


def _entry(engine: Engine, entry_id: str | None) -> dict[str, Any] | None:
    """One entry as ``save`` takes it: id, date, time and values."""
    found = next((e for e in entries(engine) if e["id"] == entry_id), None)
    return found and {key: found[key] for key in ("id", "date", "time", "values")}


def entries(engine: Engine, until: date | None = None) -> list[dict[str, Any]]:
    """Every time of measuring, oldest first: id, date, time (None when not given), the values
    per place and, with skinfolds, their sum and the number of places in it."""
    t = body_measurement.c
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.source_id, t.metric, t.value, t.extra)
            .where(t.source == manual_entries.SOURCE, t.metric.in_(SITES))
            .order_by(t.measured_at, t.updated_at, t.source_id)
        ).all()
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        day = row.extra["local_date"]
        if until and date.fromisoformat(day) > until:
            continue
        entry = found.setdefault(
            row.source_id,
            {"id": row.source_id, "date": day, "time": row.extra.get("time"), "values": {}},
        )
        entry["values"][row.metric] = row.value
    for entry in found.values():
        entry["values"] = {m: entry["values"][m] for m in SITES if m in entry["values"]}
        folds = [v for m, v in entry["values"].items() if m.startswith(SKINFOLD)]
        entry["skinfold_sum"] = round(sum(folds), 1) if folds else None
        entry["skinfold_places"] = len(folds)
    return list(found.values())


def _change(now: float, now_date: str, before: tuple[str, float] | None) -> dict[str, Any]:
    out: dict[str, Any] = {"value": now, "date": now_date, "change": None, "since": None}
    if before:
        out |= {"change": round(now - before[1], 1), "since": before[0]}
    return out


def latest(all_entries: list[dict[str, Any]]) -> dict[str, Any]:
    """The last value per place with the change since the time before, and the same for the sum
    of the skinfolds (compared with the last time the same places were measured)."""
    places = []
    for metric in SITES:
        seen = [(e["date"], e["values"][metric]) for e in all_entries if metric in e["values"]]
        if seen:
            (day, value), before = seen[-1], seen[-2] if len(seen) > 1 else None
            places.append({"metric": metric, "unit": unit(metric), **_change(value, day, before)})
    folds = [
        (frozenset(m for m in e["values"] if m.startswith(SKINFOLD)), e)
        for e in all_entries
        if e["skinfold_places"]
    ]
    total = None
    if folds:
        measured, last = folds[-1]
        same = [e for places_of, e in folds[:-1] if places_of == measured]
        before = (same[-1]["date"], same[-1]["skinfold_sum"]) if same else None
        total = {
            "unit": "mm",
            "places": [m for m in SITES if m in measured],
            **_change(last["skinfold_sum"], last["date"], before),
        }
    return {"places": places, "skinfold_sum": total}


def overview(engine: Engine, until: date | None = None) -> dict[str, Any]:
    """What the Body page shows: the places of the form, every entry and the latest values."""
    all_entries = entries(engine, until)
    return {
        "sites": [{"metric": m, "unit": unit(m), "usual": m in USUAL} for m in SITES],
        "entries": all_entries,
        "latest": latest(all_entries),
    }
