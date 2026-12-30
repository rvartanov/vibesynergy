"""What the athlete types in by hand: a weigh-in, a blood pressure reading or a done activity.

Quick add (the + in the portal's header) is the way in. An entry is stored like any source's
data, in the canonical tables with the source ``manual`` (a raw item records the payload), so
every page and tool that reads the body, blood pressure or the activities sees it. Garmin or
Withings deliver the same day too: for the day's body and blood pressure value the athlete's
own entry wins (``derive.unify``), for an activity the device's recording wins when both exist.

Every entry has an id (``manual-<random>``) and can be removed again (``remove``), which is
the undo of the portal. Nothing is computed here but the local time; the loads and zones of an
activity come from the same code as for any other.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, delete, select

from vibesynergy.core import localisation
from vibesynergy.core.ids import new_id
from vibesynergy.i18n import ENGLISH, Refusal
from vibesynergy.model import Activity, BodyMeasurement, DailyMetric, Record
from vibesynergy.normalize.normaliser import write_records
from vibesynergy.query import best_source, item_sports
from vibesynergy.store.schema import (
    activity,
    body_measurement,
    daily_metric,
)

SOURCE = "manual"
DATASET = "entry"
PREFIX = "manual-"
WEIGHT_KG = (20.0, 400.0)
SYSTOLIC = (50, 300)
DIASTOLIC = (30, 200)
PULSE = (20, 250)
MAX_MINUTES = 24 * 60
MAX_KM = 2000.0


def _moment(
    settings: Any, day: str, clock: str | None, *, not_future: bool = False
) -> tuple[datetime, date, int]:
    """The UTC moment, the local date and the UTC offset (seconds) of a local day and time.

    Without a time the default is midday. With ``not_future`` that default steps back to the
    current minute when midday has not come yet, so an entry for today made in the morning is
    not rejected as starting in the future. A time typed by the athlete is never changed."""
    try:
        local_day = date.fromisoformat(day)
    except ValueError as exc:
        raise Refusal("not a date: {value} (use YYYY-MM-DD)", at="date", value=day) from exc
    hour, minute = 12, 0
    if clock:
        try:
            hour, minute = (int(x) for x in clock.split(":")[:2])
            local = datetime(local_day.year, local_day.month, local_day.day, hour, minute)
        except ValueError as exc:
            raise Refusal("not a time: {value} (use HH:MM)", at="time", value=clock) from exc
    else:
        local = datetime(local_day.year, local_day.month, local_day.day, hour, minute)
    zone = ZoneInfo(settings.timezone)
    aware = local.replace(tzinfo=zone)
    if not_future and not clock:
        now = datetime.now(zone).replace(second=0, microsecond=0)
        if aware > now and now.date() == local_day:
            aware = now
    offset = aware.utcoffset()
    return aware.astimezone(UTC), local_day, int(offset.total_seconds()) if offset else 0


def _number(
    value: Any,
    name: str,
    low: float,
    high: float,
    unit: str | None = None,
    *,
    at: str | None = None,
) -> float:
    """``name`` is the field's label (a catalogue text), ``at`` its name in the form. ``unit``
    is the one of ``low`` and ``high``, left out where the label says it."""
    label = ENGLISH(name)
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise Refusal("{name}: give a number.", at=at, name=label) from exc
    if not low <= number <= high:
        if not unit:
            raise Refusal(
                "{name}: give a number from {low} to {high}.",
                at=at,
                name=label,
                low=f"{low:g}",
                high=f"{high:g}",
            )
        raise Refusal(
            "{name}: give a number from {low} to {high} {unit}.",
            at=at,
            shown=lambda: localisation.limits(low, high, unit),
            name=label,
            low=f"{low:g}",
            high=f"{high:g}",
            unit=unit,
        )
    return number


def _new_id() -> str:
    return new_id("manual").replace("_", "-", 1)


def _store(
    rt: Any,
    entry_id: str,
    kind: str,
    payload: dict[str, Any],
    records: list[Record],
    replaces: Iterable[str] = (),
) -> None:
    """Write one entry. ``replaces``: the metrics the entry had before; what it has at the
    moment of writing gives way, also when another change came in between. ValueError when it
    was deleted meanwhile."""
    stored = rt.raw.put(
        source=SOURCE,
        dataset=DATASET,
        item_key=entry_id,
        payload=json.dumps({"kind": kind, **payload}, sort_keys=True).encode(),
        content_type="application/json",
    )
    rt.raw.mark_normalised(stored.id)  # nothing maps it again: the records are written here
    with rt.engine.begin() as conn:
        if replaces:
            gone = conn.scalars(
                delete(body_measurement)
                .where(
                    body_measurement.c.source == SOURCE, body_measurement.c.source_id == entry_id
                )
                .returning(body_measurement.c.metric)
            ).all()
            if not gone:
                raise ValueError("this measurement is not there any more")
            replaces = {*replaces, *gone}
        write_records(conn, records, source=SOURCE, raw_item_id=stored.id)
        # A backdated reading must not become the day's value: the day's value is always the
        # chronologically latest reading of that day, whatever order they were entered in.
        measured = {r.metric for r in records if isinstance(r, BodyMeasurement)}
        _redo_daily(conn, measured | set(replaces))
    best_source.rebuild(rt.engine, rt.settings)


def add_weight(rt: Any, *, day: str, clock: str | None, kg: Any) -> dict[str, Any]:
    """A weigh-in of ``kg`` on a local day (``clock`` HH:MM; midday when left out)."""
    value = _number(kg, "Weight", *WEIGHT_KG, "kg", at="kg")
    when, local_day, _ = _moment(rt.settings, day, clock)
    entry_id = _new_id()
    extra = {"manual": True, "local_date": local_day.isoformat()}
    records: list[Record] = [
        BodyMeasurement(entry_id, when, "body.weight", value, "kg", extra),
        DailyMetric(local_day, "body.weight", value, "kg"),
    ]
    _store(rt, entry_id, "weight", {"date": day, "time": clock, "kg": value}, records)
    return {"id": entry_id, "kind": "weight", "date": local_day.isoformat(), "kg": value}


def add_blood_pressure(
    rt: Any, *, day: str, clock: str | None, systolic: Any, diastolic: Any, pulse: Any = None
) -> dict[str, Any]:
    """A blood pressure reading (mmHg) with an optional pulse (bpm)."""
    sys_value = _number(systolic, "Upper pressure (systolic)", *SYSTOLIC, "mmHg", at="systolic")
    dia_value = _number(diastolic, "Lower pressure (diastolic)", *DIASTOLIC, "mmHg", at="diastolic")
    if sys_value <= dia_value:
        raise Refusal("The upper pressure must be higher than the lower pressure.", at="systolic")
    when, local_day, _ = _moment(rt.settings, day, clock)
    entry_id = _new_id()
    values = [("bp.systolic", sys_value, "mmHg"), ("bp.diastolic", dia_value, "mmHg")]
    if pulse not in (None, ""):
        values.append(("bp.pulse", _number(pulse, "Pulse", *PULSE, "bpm", at="pulse"), "bpm"))
    extra = {"manual": True, "local_date": local_day.isoformat()}
    records: list[Record] = []
    for metric, value, unit in values:
        records.append(BodyMeasurement(entry_id, when, metric, value, unit, extra))
        records.append(DailyMetric(local_day, metric, value, unit))
    payload = {"date": day, "time": clock, **{m: v for m, v, _ in values}}
    _store(rt, entry_id, "blood_pressure", payload, records)
    return {
        "id": entry_id,
        "kind": "blood_pressure",
        "date": local_day.isoformat(),
        "systolic": sys_value,
        "diastolic": dia_value,
    }


def add_activity(
    rt: Any,
    *,
    day: str,
    clock: str | None,
    sport: str,
    name: str,
    minutes: Any,
    distance_km: Any = None,
) -> dict[str, Any]:
    """A done activity: what it was (an ``item_sports`` sport), when and how long."""
    if sport not in item_sports.SPORTS or sport == "multisport":
        raise Refusal("unknown sport: {sport}", at="sport", sport=sport)
    length = _number(minutes, "Minutes", 1, MAX_MINUTES, at="minutes")
    metres = (
        _number(distance_km, "Distance", 0, MAX_KM, "km", at="distance") * 1000
        if distance_km not in (None, "")
        else None
    )
    when, local_day, offset = _moment(rt.settings, day, clock, not_future=True)
    if when > datetime.now(UTC):
        raise Refusal("an activity cannot start in the future", at="time")
    title = (name or "").strip()[:200] or None
    entry_id = _new_id()
    seconds = length * 60
    record = Activity(
        source_id=entry_id,
        start_utc=when,
        local_date=local_day,
        sport=item_sports.plan_type(sport),
        tz_offset_s=offset,
        name=title,
        elapsed_s=seconds,
        moving_s=seconds,
        distance_m=metres,
        avg_speed=metres / seconds if metres else None,
        extra={"manual": True, "item_sport": sport},
    )
    payload = {"date": day, "time": clock, "sport": sport, "minutes": length, "name": title}
    _store(rt, entry_id, "activity", payload, [record])
    return {"id": entry_id, "kind": "activity", "date": local_day.isoformat(), "sport": sport}


def gone(engine: Engine, ids: Iterable[str]) -> set[str]:
    """Which of these entries are not there any more (undone, or deleted on their page)."""
    wanted = set(ids)
    if not wanted:
        return set()
    with engine.connect() as conn:
        for table in (body_measurement, activity):
            found = select(table.c.source_id).where(
                table.c.source == SOURCE, table.c.source_id.in_(wanted)
            )
            wanted -= set(conn.execute(found).scalars())
    return wanted


def remove(rt: Any, entry_id: str) -> bool:
    """Take a manual entry away again (the undo of quick add). The day's value goes back to
    the day's last remaining manual reading, or to another source."""
    if not entry_id.startswith(PREFIX):
        raise ValueError("not a manual entry")
    engine: Engine = rt.engine
    with engine.begin() as conn:
        rows = conn.execute(
            select(body_measurement.c.metric, body_measurement.c.measured_at).where(
                body_measurement.c.source == SOURCE, body_measurement.c.source_id == entry_id
            )
        ).all()
        found = bool(rows) or bool(
            conn.execute(
                select(activity.c.source_id).where(
                    activity.c.source == SOURCE, activity.c.source_id == entry_id
                )
            ).first()
        )
        if not found:
            return False
        conn.execute(
            delete(body_measurement).where(
                body_measurement.c.source == SOURCE, body_measurement.c.source_id == entry_id
            )
        )
        conn.execute(
            delete(activity).where(activity.c.source == SOURCE, activity.c.source_id == entry_id)
        )
        _redo_daily(conn, {r.metric for r in rows})
    best_source.rebuild(engine, rt.settings)
    return True


def in_order(row: Any) -> tuple[datetime, str]:
    """Sort key of readings: when they were taken, then when they were first typed in (readings
    without a time share midday, and correcting the first must not make it the last)."""
    return row.measured_at, row.extra.get("added") or row.updated_at.isoformat()


def _redo_daily(conn: Any, metrics: Iterable[str]) -> None:
    """Rewrite the manual daily rows of ``metrics`` from the readings that remain: the day's
    last reading. Rows of days without a manual reading are dropped."""
    for metric in metrics:
        conn.execute(
            delete(daily_metric).where(
                daily_metric.c.source == SOURCE, daily_metric.c.metric == metric
            )
        )
        last: dict[date, Any] = {}
        rows = conn.execute(
            select(body_measurement).where(
                body_measurement.c.source == SOURCE, body_measurement.c.metric == metric
            )
        ).all()
        for row in sorted(rows, key=in_order):
            last[date.fromisoformat(row.extra["local_date"])] = row
        for day, row in last.items():
            conn.execute(
                daily_metric.insert().values(
                    subject_id=row.subject_id,
                    date=day,
                    metric=metric,
                    value=row.value,
                    unit=row.unit,
                    source=SOURCE,
                    raw_item_id=row.raw_item_id,
                    updated_at=row.updated_at,
                )
            )
