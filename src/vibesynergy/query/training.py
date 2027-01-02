"""Training and intraday queries (docs/MCP.md §3.4 to §3.6).

Load model: the performance management chart (Banister). CTL is a 42-day and ATL a 7-day
exponentially weighted average of daily load. Loads:

- ``vibesynergy`` (the default everywhere: portal, MCP, coach): VibeSynergy's own load per
  activity (``activity_loads``: power, pace or the heart-rate stream, from the thresholds
  valid that day), form is the same day's CTL - ATL. See ``query.fitness_model``.
- ``trimp``: Banister's TRIMP from each activity's duration and average heart rate; ``tss``
  from power and FTP; ``garmin``, Garmin's per-activity training load. For these, TSB = CTL -
  ATL of the previous day. Alternatives for comparison over MCP; nothing leads on them.
"""

from __future__ import annotations

import math
import threading
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as pads
from sqlalchemy import ColumnElement, Engine, and_, func, select

from vibesynergy import ai_view
from vibesynergy.core.timeutil import Window
from vibesynergy.query import series as qs
from vibesynergy.query import snapshot
from vibesynergy.query.plan import family as plan_family
from vibesynergy.store.db import write_if_free
from vibesynergy.store.parquet import ParquetStore
from vibesynergy.store.schema import activity_unified, daily_unified, zone_set

if TYPE_CHECKING:
    from vibesynergy.query import own_load
    from vibesynergy.query.fitness_model import FormBands, LoadHistory, Zones

CURVE_DURATIONS = (5, 15, 30, 60, 120, 300, 600, 1200, 1800, 3600)
FITNESS_METRICS = (
    "fitness.vo2max.run",
    "fitness.vo2max.ride",
    "fitness.fitness_age",
    "fitness.race_pred.5k",
    "fitness.race_pred.10k",
    "fitness.race_pred.half",
    "fitness.race_pred.marathon",
)


LOADS = ("vibesynergy", "trimp", "garmin", "tss")
BEST_DISTANCES = (400, 1000, 1609.34, 5000, 10000, 21097.5)
# Faster than this between two samples is not running (a bike, car or train mid-activity);
# best efforts are only looked for between such stretches.
MAX_RUN_SPEED = 6.0  # m/s, 2:47 per km, averaged over NOT_RUNNING_S
NOT_RUNNING_S = 10
DEFAULT_REST_HR = 60.0
# Banister's weighting of heart-rate reserve (y = k * e^(b * hrr)); the male one when unset.
TRIMP_WEIGHTS = {"male": (0.64, 1.92), "female": (0.86, 1.67)}


def trimp(minutes: float, avg_hr: float, rest_hr: float, max_hr: float, sex: str | None) -> float:
    """Banister's TRIMP: minutes x heart-rate reserve x a weighting that grows with effort."""
    if max_hr <= rest_hr:
        return 0.0
    hrr = min(max((avg_hr - rest_hr) / (max_hr - rest_hr), 0.0), 1.0)
    k, b = TRIMP_WEIGHTS.get(sex or "male", TRIMP_WEIGHTS["male"])
    return minutes * hrr * k * math.exp(b * hrr)


def hr_profile(engine: Engine, athlete: dict[str, Any] | None = None) -> dict[str, Any]:
    """Max and resting heart rate for TRIMP: the config, else the highest max HR in the zone
    history, else the confirmed one of Zones & thresholds, else the highest the workouts of the
    last 12 months show; and the median resting HR on record. So the load needs no zones of a
    watch brand."""
    athlete = athlete or {}
    max_hr, max_from = athlete.get("max_hr"), "config"
    if max_hr is None:
        with engine.connect() as conn:
            max_hr = conn.execute(
                select(func.max(zone_set.c.max_value)).where(zone_set.c.kind == "hr")
            ).scalar()
        max_from = "heart-rate zones"
        if max_hr is None:
            from vibesynergy.query import request_memo

            # Reads the workouts of a year, and one page asks for it several times.
            # One snapshot is one moment, whichever reader looks at it.
            seen = getattr(engine, "conn", engine)
            max_hr, max_from = request_memo.once(
                ("training.max_hr", seen), lambda: _max_hr_without_zones(engine)
            )
    rest_hr, rest_from = athlete.get("resting_hr"), "config"
    if rest_hr is None:
        # The database sorts and hands over one row. Reading every day here (years of them,
        # several times a page) made a page wait for a computing job at each row. One statement,
        # so a rebuild of the daily values cannot land between counting and picking.
        resting_days = daily_unified.c.metric == "hr.resting"
        middle = select(func.count() // 2).where(resting_days).scalar_subquery()
        with engine.connect() as conn:
            resting = conn.execute(
                select(daily_unified.c.value)
                .where(resting_days)
                .order_by(daily_unified.c.value)
                .limit(1)
                .offset(middle)
            ).scalar()
        rest_hr = DEFAULT_REST_HR if resting is None else resting
        rest_from = "default" if resting is None else "median resting HR"
    return {
        "max_hr": float(max_hr) if max_hr else None,
        "rest_hr": float(rest_hr),
        "sex": athlete.get("sex"),
        "max_from": max_from,
        "rest_from": rest_from,
    }


def _max_hr_without_zones(engine: Engine) -> tuple[float | None, str]:
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import thresholds

    confirmed = [
        float(found["max_hr"]["value"])
        for found in thresholds.current_values(engine).values()
        if found.get("max_hr")
    ]
    if confirmed:
        return max(confirmed), "zones & thresholds"
    return thresholds.highest_seen_hr(engine, utc_now().date()), "workouts"


def daily_trimp(
    engine: Engine,
    window: Window,
    profile: dict[str, Any],
    *,
    sport: str | None = None,
    include_coaching: bool = True,
) -> dict[date, float]:
    t = activity_unified
    where = [t.c.local_date.between(window.start, window.end), t.c.avg_hr.is_not(None)]
    if sport:
        where.append(t.c.sport.ilike(f"%{sport}%"))
    if not include_coaching:
        where.append(t.c.kind.is_distinct_from("coaching"))
    out: dict[date, float] = defaultdict(float)
    if not profile["max_hr"]:
        return out
    where.append(t.c.group_id.not_in(second_records(engine, window.start, window.end, *where)))
    with engine.connect() as conn:
        for day, seconds, avg_hr in conn.execute(
            select(t.c.local_date, qs.activity_column("moving_s"), t.c.avg_hr).where(and_(*where))
        ):
            if seconds:
                out[day] += trimp(
                    seconds / 60, avg_hr, profile["rest_hr"], profile["max_hr"], profile["sex"]
                )
    return out


def ftp_by_sport(engine: Engine) -> dict[str, float]:
    """The latest FTP per sport from the power zone history (e.g. cycling, running)."""
    out: dict[str, float] = {}
    with engine.connect() as conn:
        for sport, threshold in conn.execute(
            select(zone_set.c.sport, zone_set.c.threshold)
            .where(zone_set.c.kind == "power", zone_set.c.threshold.is_not(None))
            .order_by(zone_set.c.valid_from)
        ):
            out[sport] = float(threshold)
    return out


def tss(seconds: float, power: float, ftp: float) -> float:
    """Training Stress Score: hours x IF^2 x 100, IF = (normalized) power / FTP."""
    intensity = power / ftp
    return seconds / 3600 * intensity * intensity * 100


def daily_tss(
    engine: Engine,
    window: Window,
    ftps: dict[str, float],
    *,
    sport: str | None = None,
    include_coaching: bool = True,
) -> dict[date, float]:
    """TSS per day from activities with power and an FTP for their sport (normalized power
    when present, else average power, which reads low for uneven efforts)."""
    t = activity_unified
    where = [
        t.c.local_date.between(window.start, window.end),
        (t.c.norm_power.is_not(None)) | (t.c.avg_power.is_not(None)),
    ]
    if sport:
        where.append(t.c.sport.ilike(f"%{sport}%"))
    if not include_coaching:
        where.append(t.c.kind.is_distinct_from("coaching"))
    where.append(t.c.group_id.not_in(second_records(engine, window.start, window.end, *where)))
    out: dict[date, float] = defaultdict(float)
    with engine.connect() as conn:
        for day, kind, seconds, norm, avg in conn.execute(
            select(
                t.c.local_date,
                t.c.sport,
                qs.activity_column("moving_s"),
                t.c.norm_power,
                t.c.avg_power,
            ).where(and_(*where))
        ):
            text = (kind or "").lower()
            ftp = (
                ftps.get("running")
                if "run" in text
                else ftps.get("cycling")
                if "cycl" in text
                else None
            )
            if ftp and seconds:
                out[day] += tss(seconds, norm or avg, ftp)
    return out


# Garmin's threshold history (zone_set) by family and metric: (sport, kind, which value).
_GARMIN_THRESHOLDS = {
    ("ride", "ftp"): ("cycling", "power", "threshold"),
    ("ride", "lthr"): ("cycling", "hr", "threshold"),
    ("ride", "max_hr"): ("cycling", "hr", "max_value"),
    ("run", "lthr"): ("running", "hr", "threshold"),
    ("run", "max_hr"): ("running", "hr", "max_value"),
    ("swim", "lthr"): ("swimming", "hr", "threshold"),
    ("swim", "max_hr"): ("swimming", "hr", "max_value"),
    # No CSS: Garmin's oldest one (1.000 m/s since 2023) is a placeholder that never matched
    # the athlete's swims; its later ones are the confirmed values.
    ("other", "lthr"): ("default", "hr", "threshold"),
    ("other", "max_hr"): ("default", "hr", "max_value"),
}


class ThresholdTimeline:
    """The thresholds valid on a given day, per family: the confirmed ones (Zones &
    thresholds, from the day they were set) before Garmin's zone history, and before the first
    known value the oldest one (nothing older is known; not for CSS, see ``NO_BACKFILL``)."""

    def __init__(self, engine: Engine, athlete: dict[str, Any] | None = None) -> None:
        from vibesynergy.query import thresholds

        self.profile = hr_profile(engine, athlete)
        series: dict[tuple[str, str], list[tuple[date, int, float]]] = defaultdict(list)
        # Priority 1 (confirmed) wins over 0 (Garmin) on the same day.
        for row in thresholds._ledger(engine):  # pyright: ignore[reportPrivateUsage]
            fam = str({"bike": "ride"}.get(row["sport"], row["sport"]))
            when = row["date_set"]
            if row["status"] in ("current", "superseded") and when:
                series[(fam, row["metric"])].append(
                    (date.fromisoformat(str(when)), 1, float(row["value"]))
                )
        with engine.connect() as conn:
            rows = conn.execute(
                select(
                    zone_set.c.sport,
                    zone_set.c.kind,
                    zone_set.c.valid_from,
                    zone_set.c.threshold,
                    zone_set.c.max_value,
                ).where(zone_set.c.source == "garmin")
            ).all()
        for (fam, metric), (sport, kind, which) in _GARMIN_THRESHOLDS.items():
            for row in rows:
                if row.sport != sport or row.kind != kind:
                    continue
                value = row.threshold if which == "threshold" else row.max_value
                if not value:
                    continue
                series[(fam, metric)].append((row.valid_from, 0, float(value)))
        self.series = {key: sorted(points) for key, points in series.items()}
        self._cache: dict[date, Any] = {}

    # Before the first known value the oldest one stands in, except for CSS: swims before
    # the first confirmed CSS count on heart rate (a guessed CSS weighs them arbitrarily).
    NO_BACKFILL = frozenset({("swim", "css")})

    def value(self, fam: str, metric: str, day: date) -> float | None:
        points = self.series.get((fam, metric))
        if not points:
            return None
        found = None
        for when, _priority, value in points:
            if when > day:
                break
            found = value
        if found is None and (fam, metric) not in self.NO_BACKFILL:
            found = points[0][2]
        return found

    def on(self, day: date):
        from vibesynergy.query import own_load

        if day not in self._cache:
            fams = ("ride", "run", "swim", "other")
            general = float(self.profile.get("max_hr") or 0)  # 0: no heart-rate load
            top = {f: self.value(f, "max_hr", day) or general for f in fams}
            # No LTHR known yet: 90 % of max heart rate, the usual estimate (Friel), so a new
            # install has a heart-rate load until Zones & thresholds has a real one.
            lthr = {
                f: v
                for f in fams
                if (v := self.value(f, "lthr", day) or (round(0.9 * top[f]) if top[f] else None))
            }
            self._cache[day] = own_load.Inputs(
                ftp=self.value("ride", "ftp", day),
                css=self.value("swim", "css", day),
                threshold_pace=self.value("run", "threshold_pace", day),
                lthr=lthr,
                max_hr=top,
                rest_hr=float(self.profile.get("rest_hr") or DEFAULT_REST_HR),
            )
        return self._cache[day]


def threshold_timeline(engine: Engine, athlete: dict[str, Any] | None = None) -> ThresholdTimeline:
    """The threshold timeline, built once per portal request (#594); a new one elsewhere."""
    from vibesynergy.query import request_memo

    return request_memo.once(
        (
            "training.timeline",
            getattr(engine, "conn", engine),
            repr(sorted((athlete or {}).items(), key=str)),
        ),
        lambda: ThresholdTimeline(engine, athlete),
    )


def activity_loads(
    engine: Engine,
    window: Window,
    athlete: dict[str, Any] | None = None,
    *,
    parquet: ParquetStore | None = None,
    sport: str | None = None,
    include_coaching: bool = True,
    keep_twins: bool = False,
) -> list[dict[str, Any]]:
    """VibeSynergy's own load per activity in ``window``: day, id, method and load. A session
    stored twice counts once; with ``keep_twins`` its other record is in the list too, marked
    ``twin``. Kept in ``activity_load`` and computed again only when what it came from changed
    (the activity, its stream or the thresholds). Without ``parquet`` the heart-rate average
    stands in for the stream, and nothing is stored, so the stored value always comes from the
    stream."""
    from vibesynergy.query import own_load

    found = _loads_with_kind(
        engine, window, athlete, parquet=parquet, sport=sport, include_coaching=include_coaching
    )
    kept = own_load.without_duplicates([item for item, _coaching in found])
    if not keep_twins:
        return kept
    once = {item["id"] for item in kept}
    return kept + [{**item, "twin": True} for item, _c in found if item["id"] not in once]


def _computed_load(
    method: str,
    fam: str,
    seconds: float,
    row: dict[str, Any],
    inputs: own_load.Inputs,
    stream: tuple[list[float], list[float | None]] | None = None,
) -> tuple[float, str]:
    from vibesynergy.query import own_load

    return own_load.load_with_method(
        method,
        fam,
        seconds,
        np_watts=row["norm_power"],
        avg_power=row["avg_power"],
        avg_hr=row["avg_hr"],
        speed=row["avg_speed"],
        inputs=inputs,
        stream=stream,
    )


# Loads worked out from a heart-rate stream in this process, by stream file (a rewritten one
# counts again) and fingerprint, oldest first. ``activity_load`` cannot hold them all: a
# read-only snapshot stores nothing, and what an AI may not read as stored is never stored for
# it. Without this the daily coaching page read the same streams several times per visit.
_STREAM_LOADS: dict[tuple[str, int, int, str], tuple[float, str]] = {}
_STREAM_LOADS_KEPT = 20_000
_STREAM_LOADS_LOCK = threading.Lock()


def _stream_load(
    parquet: ParquetStore,
    fingerprint: str,
    fam: str,
    seconds: float,
    row: dict[str, Any],
    inputs: own_load.Inputs,
) -> tuple[float, str]:
    """The load from the heart-rate stream, worked out once per fingerprint. The lock is held
    for one stream at a time, so pages that need the same loads share the work."""
    path = parquet.stream_path(row["stream_key"])
    file = path.stat()
    key = (str(path), file.st_mtime_ns, file.st_size, fingerprint)
    with _STREAM_LOADS_LOCK:
        if (known := _STREAM_LOADS.get(key)) is not None:
            return known
        table = parquet.read_stream(row["stream_key"], ["t", "hr"])
        if "hr" in table.column_names:
            stream = (_seconds(table), table.column("hr").to_pylist())
            found = _computed_load("hr_stream", fam, seconds, row, inputs, stream)
        else:
            found = _computed_load("hr", fam, seconds, row, inputs)
        while len(_STREAM_LOADS) >= _STREAM_LOADS_KEPT:
            del _STREAM_LOADS[next(iter(_STREAM_LOADS))]
        _STREAM_LOADS[key] = found
        return found


def _loads_with_kind(
    engine: Engine,
    window: Window,
    athlete: dict[str, Any] | None = None,
    *,
    parquet: ParquetStore | None = None,
    sport: str | None = None,
    include_coaching: bool = True,
) -> list[tuple[dict[str, Any], bool]]:
    """``activity_loads`` before twins are dropped, each with whether it is a training you
    give (coaching): one pass gives both the load with and without coaching (#203). The views
    of one snapshot ask for the same months again and again: that is worked out once (#931)."""
    kept = snapshot.read_cache(engine)
    if kept is None:
        return _read_loads(engine, window, athlete, parquet, sport, include_coaching)
    key = ("loads", str(window), repr(athlete), parquet is not None, sport, include_coaching)
    if key not in kept:
        kept[key] = _read_loads(engine, window, athlete, parquet, sport, include_coaching)
    return [(dict(item), coaching) for item, coaching in kept[key]]


def _load_fields() -> tuple[Any, ...]:
    t = activity_unified
    return (
        t.c.group_id, t.c.local_date, t.c.sport, t.c.moving_s, t.c.elapsed_s, t.c.norm_power,
        t.c.avg_power, t.c.avg_hr, t.c.avg_speed, t.c.stream_key, t.c.start_utc, t.c.kind,
    )  # fmt: skip


def _load_family(row: Any) -> str:
    from vibesynergy.query import plan as plan_q

    return plan_q.family(row["sport"]) or "other"


def _method_of(
    row: Any, fam: str, inputs: own_load.Inputs, parquet: ParquetStore | None
) -> str | None:
    """``own_load.method_for`` this activity; looks whether a stream is there, not in it."""
    from vibesynergy.query import own_load

    has_stream = bool(
        parquet is not None
        and row["stream_key"]
        and fam != "swim"  # in the water the average beats the stream (measured 11-11)
        and parquet.stream_path(row["stream_key"]).exists()
    )
    return own_load.method_for(
        fam,
        np_watts=row["norm_power"],
        avg_power=row["avg_power"],
        avg_hr=row["avg_hr"],
        speed=row["avg_speed"],
        has_stream=has_stream,
        inputs=inputs,
    )


def _read_loads(
    engine: Engine,
    window: Window,
    athlete: dict[str, Any] | None,
    parquet: ParquetStore | None,
    sport: str | None,
    include_coaching: bool,
) -> list[tuple[dict[str, Any], bool]]:
    from sqlalchemy.dialects.sqlite import insert

    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import own_load
    from vibesynergy.store.schema import activity_load

    timeline = threshold_timeline(engine, athlete)
    t = activity_unified
    where: list[Any] = [t.c.local_date.between(window.start, window.end)]
    if sport:
        where.append(t.c.sport.ilike(f"%{sport}%"))
    if not include_coaching:
        where.append(t.c.kind.is_distinct_from("coaching"))
    with engine.connect() as conn:
        found = conn.execute(select(*_load_fields()).where(and_(*where)))
        rows = [dict(r._mapping) for r in found]
        stored = {
            r.group_id: r
            for r in conn.execute(
                select(activity_load).where(
                    activity_load.c.group_id.in_([r["group_id"] for r in rows])
                )
            )
        }
    out, fresh = [], []
    for row in rows:
        seconds = row["moving_s"] or row["elapsed_s"] or 0
        if seconds <= 0 or str(row["sport"] or "").lower() in own_load.PARENT_SPORTS:
            continue
        fam = _load_family(row)
        inputs = timeline.on(row["local_date"])
        method = _method_of(row, fam, inputs, parquet)
        key = own_load.fingerprint(method, fam, row, inputs)
        hit = stored.get(row["group_id"])
        if hit is not None and hit.inputs == key:
            method, load = hit.method, hit.load
        elif method is None:
            load = 0.0
        else:
            if method == "hr_stream" and parquet is not None:
                load, method = _stream_load(parquet, key, fam, float(seconds), row, inputs)
            else:
                load, method = _computed_load(method, fam, float(seconds), row, inputs)
            if parquet is not None:
                fresh.append(
                    {"group_id": row["group_id"], "inputs": key, "method": method,
                     "load": round(load, 2), "computed_at": utc_now()}
                )  # fmt: skip
        item = {
            "date": row["local_date"],
            "id": row["group_id"],
            "method": method,
            "load": load,
            "family": fam,
            "start": row["start_utc"],
            "seconds": float(seconds),
        }
        out.append((item, row["kind"] == "coaching"))
    # Inside a read-only snapshot (the coach capturing the state of the day) there is no
    # transaction of our own to write in: the loads are used now and kept by a later read.
    if fresh and hasattr(engine, "begin"):
        keep = ai_view.same_load(engine, [item["group_id"] for item in fresh])
        fresh = [item for item in fresh if item["group_id"] in keep]
        with write_if_free(engine) as conn:
            for chunk in range(0, len(fresh), 500):
                statement = insert(activity_load).values(fresh[chunk : chunk + 500])
                conn.execute(
                    statement.on_conflict_do_update(
                        index_elements=["group_id"],
                        set_={
                            k: statement.excluded[k]
                            for k in ("inputs", "method", "load", "computed_at")
                        },
                    )
                )
    return out


def own_loads(engine: Engine, window: Window, ids: list[str]) -> dict[str, float]:
    """VibeSynergy's load per activity id: the stored one (from the stream), else computed
    from the heart-rate average for now (the next fitness computation stores the stream's).
    An activity there is nothing to count with is left out: unknown is never a zero."""
    return {gid: load for gid, (load, _method) in _own_methods(engine, window, ids).items()}


def _own_methods(
    engine: Engine, window: Window, ids: list[str]
) -> dict[str, tuple[float, str | None]]:
    """``own_loads`` with how each was counted."""
    from vibesynergy.store.schema import activity_load

    if not ids:
        return {}
    table = activity_load
    with engine.connect() as conn:
        found = {
            r.group_id: (float(r.load), r.method)
            for r in conn.execute(
                select(table.c.group_id, table.c.load, table.c.method).where(
                    table.c.group_id.in_(ids)
                )
            )
        }
    missing = [i for i in ids if i not in found]
    if missing:
        athlete, parquet = ai_view.load_from(engine)
        for item in activity_loads(engine, window, athlete, parquet=parquet):
            if item["id"] in missing and item["method"]:
                found[item["id"]] = (item["load"], item["method"])
    return found


def second_records(
    engine: Any, start: date, end: date, *where: ColumnElement[bool]
) -> frozenset[str]:
    """The activities from ``start`` to ``end`` that are a second record of another one there:
    the ones to leave out of every total, so hours and distance count a session once, as its
    load does (``own_load.without_duplicates``, the one rule). ``where``: what else the total
    asks of an activity; a record only gives way to one that is in the same total. A day on
    either side is read along, for two records on either side of midnight."""
    return frozenset(counting_records(engine, start, end, *where))


def counting_records(
    engine: Any, start: date, end: date, *where: ColumnElement[bool], read_streams: bool = True
) -> dict[str, str]:
    """``second_records``, each with the record it gives way to. Without ``read_streams`` a
    heart-rate stream that is there counts as a good one, so a total over every year opens
    none (``_methods``)."""
    kept = snapshot.read_cache(engine) if not where else None
    key = ("second_records", start, end, read_streams)
    if kept is not None and key in kept:
        return kept[key]
    t = activity_unified
    seconds = func.coalesce(func.nullif(t.c.moving_s, 0), t.c.elapsed_s)
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.group_id, t.c.sport, t.c.start_utc, seconds, t.c.local_date, t.c.kind)
            .where(
                t.c.local_date.between(start - timedelta(days=1), end + timedelta(days=1)),
                t.c.start_utc.is_not(None),
                seconds > 0,
                *where,
            )
            .order_by(t.c.start_utc)
        ).all()
    # Only records that overlap another one can be a double: mostly there are none.
    near: list[Any] = []
    last, until = None, None
    for row in rows:
        ends = row[2] + timedelta(seconds=row[3])
        if until is not None and row[2] < until:
            near += [row] if near and near[-1] is last else [last, row]
        last, until = row, ends if until is None else max(until, ends)
    found = _second_of(engine, near, read_streams) if near else {}
    if kept is not None:
        kept[key] = found
    return found


def _methods(engine: Engine, ids: list[str]) -> dict[str, str | None]:
    """How the load of these activities is counted: as stored, else as it would be by what
    there is of it, without working out a load."""
    from vibesynergy.store.schema import activity_load

    athlete, parquet = ai_view.load_from(engine)
    t = activity_unified
    with engine.connect() as conn:
        stored = select(activity_load.c.group_id, activity_load.c.method)
        kept = conn.execute(stored.where(activity_load.c.group_id.in_(ids)))
        found = {r.group_id: r.method for r in kept}
        missing = [i for i in ids if i not in found]
        rows = conn.execute(select(*_load_fields()).where(t.c.group_id.in_(missing))).mappings()
        rows = rows.all() if missing else []
    timeline = threshold_timeline(engine, athlete) if rows else None
    for row in rows:
        if timeline is not None:
            inputs = timeline.on(row["local_date"])
            found[row["group_id"]] = _method_of(row, _load_family(row), inputs, parquet)
    return found


def _second_of(engine: Engine, rows: list[Any], read_streams: bool) -> dict[str, str]:
    """``counting_records`` among the rows it read that overlap another one."""
    from vibesynergy.query import own_load
    from vibesynergy.query import plan as plan_q

    ids = [r.group_id for r in rows]
    if read_streams:
        window = Window(min(r.local_date for r in rows), max(r.local_date for r in rows))
        methods = {i: method for i, (_, method) in _own_methods(engine, window, ids).items()}
    else:
        methods = _methods(engine, ids)
    items = [
        {
            "id": gid,
            "family": plan_q.family(sport) or "other",
            "start": start,
            "seconds": float(seconds),
            "method": methods.get(gid),
            "given": kind == "coaching",
        }
        for gid, sport, start, seconds, _day, kind in rows
        if str(sport or "").lower() not in own_load.PARENT_SPORTS
    ]
    gave_way: dict[str, str] = {}
    own_load.without_duplicates(items, gave_way)
    return gave_way


def load_of_activity(rt, group_id: str) -> dict[str, Any] | None:
    """VibeSynergy's load for one activity and how it was counted (the activity page)."""
    with rt.engine.connect() as conn:
        day = conn.scalar(
            select(activity_unified.c.local_date).where(activity_unified.c.group_id == group_id)
        )
    if day is None:
        return None
    found = activity_loads(
        rt.engine, Window(day, day), rt.settings.athlete, parquet=getattr(rt, "parquet", None)
    )
    item = next((x for x in found if x["id"] == group_id), None)
    if item is None or not item["method"]:
        return None
    return {"load": round(item["load"]), "method": item["method"]}


def _daily_sum(found: list[tuple[dict[str, Any], bool]], *, coaching: bool) -> dict[date, float]:
    """Load per day of ``_loads_with_kind``, twins dropped like ``activity_loads`` does;
    ``coaching=False`` leaves the trainings you give out."""
    from vibesynergy.query import own_load

    items = [item for item, is_coaching in found if coaching or not is_coaching]
    daily: dict[date, float] = defaultdict(float)
    for item in own_load.without_duplicates(items):
        daily[item["date"]] += item["load"]
    return daily


def training_load(
    engine: Engine,
    window: Window,
    *,
    sport: str | None = None,
    load: str = "vibesynergy",
    athlete: dict[str, Any] | None = None,
    include_coaching: bool = True,
    warmup_days: int = 126,
    raw=None,
    parquet: ParquetStore | None = None,
) -> dict[str, Any]:
    if load not in LOADS:
        raise ValueError(f"load must be one of {', '.join(LOADS)}")
    # Default warm-up is 3 x the 42-day CTL constant, before the window starts.
    warmup = Window(window.start - timedelta(days=warmup_days), window.end)
    profile = None
    found: list[tuple[dict[str, Any], bool]] = []
    if load == "trimp":
        profile = hr_profile(engine, athlete)
        daily = daily_trimp(engine, warmup, profile, sport=sport, include_coaching=include_coaching)
    elif load == "tss":
        daily = daily_tss(
            engine, warmup, ftp_by_sport(engine), sport=sport, include_coaching=include_coaching
        )
    elif load == "vibesynergy":
        # The coach and the assessments read hr_profile whatever the model (8-11 crash).
        profile = hr_profile(engine, athlete)
        # One pass over the activities gives the load with and without coaching (#203).
        found = _loads_with_kind(
            engine,
            warmup,
            athlete,
            parquet=parquet,
            sport=sport,
            include_coaching=include_coaching,
        )
        daily = _daily_sum(found, coaching=True)
    else:
        t = activity_unified
        where = [t.c.local_date.between(warmup.start, warmup.end)]
        if sport:
            where.append(t.c.sport.ilike(f"%{sport}%"))
        if not include_coaching:
            where.append(t.c.kind.is_distinct_from("coaching"))
        where.append(t.c.group_id.not_in(second_records(engine, warmup.start, warmup.end, *where)))
        daily = defaultdict(float)
        with engine.connect() as conn:
            for day, value in conn.execute(
                select(t.c.local_date, t.c.training_load).where(and_(*where))
            ):
                daily[day] += value or 0.0
    coaching_daily = {}
    if include_coaching:
        if load == "trimp":
            all_daily = daily_trimp(engine, warmup, profile, sport=sport, include_coaching=True)
            own_daily = daily_trimp(engine, warmup, profile, sport=sport, include_coaching=False)
        elif load == "tss":
            ftps = ftp_by_sport(engine)
            all_daily = daily_tss(engine, warmup, ftps, sport=sport, include_coaching=True)
            own_daily = daily_tss(engine, warmup, ftps, sport=sport, include_coaching=False)
        elif load == "vibesynergy":
            all_daily = daily
            own_daily = _daily_sum(found, coaching=False)
        else:
            own_daily = defaultdict(float)
            with engine.connect() as conn:
                for day, value in conn.execute(
                    select(t.c.local_date, t.c.training_load).where(
                        and_(*where), t.c.kind.is_distinct_from("coaching")
                    )
                ):
                    own_daily[day] += value or 0.0
            all_daily = daily
        coaching_daily = {
            d: round(value - own_daily.get(d, 0), 1)
            for d, value in all_daily.items()
            if value != own_daily.get(d, 0)
        }
    ctl = atl = 0.0
    rows = []
    k_ctl, k_atl = 1 - math.exp(-1 / 42), 1 - math.exp(-1 / 7)
    for d in warmup.days():
        tsb = ctl - atl
        day_load = daily.get(d, 0.0)
        ctl += (day_load - ctl) * k_ctl
        atl += (day_load - atl) * k_atl
        if d >= window.start:
            rows.append([str(d), round(day_load, 1), round(ctl, 1), round(atl, 1), round(tsb, 1)])
    last = rows[-1] if rows else None
    ramp = None
    if len(rows) >= 8:
        ramp = round(rows[-1][2] - rows[-8][2], 1)
    from vibesynergy.query import fitness_model

    form_bands = fitness_model.bands(engine)
    history = fitness_model.load_history(engine, window.end)
    form = form_bands.label(last[4]) if last else None
    result = {
        "columns": ["date", "load", "ctl", "atl", "tsb"],
        "rows": rows,
        "coaching_daily_load": {str(d): v for d, v in coaching_daily.items() if d >= window.start},
        "include_coaching": include_coaching,
        "current": {
            "ctl": last[2],
            "atl": last[3],
            "tsb": last[4],
            "form": form,
            "ctl_ramp_7d": ramp,
        }
        if last
        else None,
        "form_bands": form_bands.payload(),
        "history": history.payload(),
        "load": load,
        "load_metric": {
            "trimp": "TRIMP (Banister) from duration and average heart rate",
            "tss": "TSS from power and FTP (normalized power when present, else average "
            "power); activities without power add nothing",
            "garmin": "Garmin training load per activity",
            "vibesynergy": "VibeSynergy's own load: power (TSS) for rides with power, else heart "
            "rate (scaled so an hour at LTHR is 100), else pace; from the confirmed thresholds",
        }[load],
        "hr_profile": profile,
        "warmup_note": (
            f"CTL/ATL start {warmup_days} days before the period so early values are settled; "
            "history before the first synced activity counts as zero."
            if warmup_days
            else "CTL/ATL start at the beginning of the period; earlier history counts as zero."
        ),
    }
    # The five form zones for every load, on the knowledge base's bounds (#247).
    zones = fitness_model.zones(engine)
    if load == "vibesynergy":
        return _judged(_vibesynergy_shape(result, zones, form_bands), zones, history)
    if result["current"]:
        ctl, tsb = result["current"]["ctl"], result["current"]["tsb"]
        result["current"] = {
            **result["current"],
            "form_pct": fitness_model.form_pct(ctl, tsb),
            "form_zone": fitness_model.form_zone(ctl, tsb, zones),
        }
    return _judged(result, zones, history)


def _judged(result: dict[str, Any], found: Zones | None, history: LoadHistory) -> dict[str, Any]:
    """The form zone of every day (``row_zones``, None without the knowledge base's
    bounds), so a chart can colour form by zone (#218) without knowing the bounds. Before
    four weeks of training there is no zone, band or ramp: the numbers only."""
    from vibesynergy.query import fitness_model

    result["row_zones"] = [
        fitness_model.form_zone(r[2], r[4], found)
        if history.judged(date.fromisoformat(r[0]))
        else None
        for r in result["rows"]
    ]
    if result["current"] and not history.enough:
        result["current"] = {
            **result["current"],
            "form": None,
            "form_zone": None,
            "ctl_ramp_7d": None,
        }
    return result


def _vibesynergy_shape(
    result: dict[str, Any],
    found: Zones | None,
    form_bands: FormBands,
) -> dict[str, Any]:
    """VibeSynergy's own model in the same shape as intervals.icu's fitness, so the
    Form tab, the dashboard and the coach read it unchanged."""
    from vibesynergy.query import fitness_model

    rows = []
    for i, (day, load, ctl, atl, _previous) in enumerate(result["rows"]):
        tsb = round(ctl - atl, 1)  # form = same-day CTL - ATL, like intervals.icu
        ramp = round(ctl - result["rows"][i - 7][2], 1) if i >= 7 else None
        rows.append(
            [
                day,
                load,
                ctl,
                atl,
                tsb,
                ramp,
                fitness_model.form_pct(ctl, tsb),
                "vibesynergy",
                "vibesynergy",
            ]
        )
    current = result["current"]
    if current and rows:
        ctl, atl, tsb = rows[-1][2], rows[-1][3], rows[-1][4]
        current = {
            **current,
            "tsb": tsb,
            "form_pct": fitness_model.form_pct(ctl, tsb),
            "form_zone": fitness_model.form_zone(ctl, tsb, found),
            "form": form_bands.label(tsb),
            "source": "vibesynergy",
        }
    return {
        **result,
        "columns": [
            "date",
            "load",
            "ctl",
            "atl",
            "tsb",
            "ramp",
            "form_pct",
            "source",
            "load_source",
        ],
        "rows": rows,
        "current": current,
        "source": "vibesynergy",
        "days_by_source": {"intervals": 0, "computed": 0, "vibesynergy": len(rows)},
        "load_days_by_source": {"vibesynergy": len(rows)},
        "has_intervals": False,
    }


# Dashboard and the Training page share this snapshot. 180 days is long enough for CTL
# (42-day constant) to forget a zero start. The window ends on ``today``.
CURRENT_WARMUP_DAYS = 180


def current_load(rt, today: date) -> dict[str, Any]:
    """CTL, ATL and TSB for ``today``, after a fixed 180-day warm-up ending that day."""
    return load_snapshot(rt, today)[0]


def load_snapshot(
    rt, today: date, engine: Engine | None = None
) -> tuple[dict[str, Any], list[list[Any]]]:
    """``current_load`` and the daily rows it came from (oldest first, ``today`` last), so
    the start page slices its 28 days from the same series instead of computing it again.
    ``engine``: what to read from when that is not ``rt.engine`` (an open snapshot)."""
    start = today - timedelta(days=CURRENT_WARMUP_DAYS - 1)
    result = training_load(
        rt.engine if engine is None else engine,
        Window(start, today),
        athlete=rt.settings.athlete,
        warmup_days=0,
        load="vibesynergy",
        raw=getattr(rt, "raw", None),
        parquet=getattr(rt, "parquet", None),
    )
    current = result.get("current") or {}
    return {
        "ctl": current.get("ctl"),
        "atl": current.get("atl"),
        "tsb": current.get("tsb"),
        "form": current.get("form"),
        "form_zone": current.get("form_zone"),
        "form_pct": current.get("form_pct"),
        "form_bands": result.get("form_bands"),
        "ctl_ramp_7d": current.get("ctl_ramp_7d"),
        "history": result["history"],
        "source": current.get("source"),
    }, result["rows"]


def volume(
    engine: Engine,
    window: Window,
    *,
    granularity: str = "week",
    by: str = "sport",
    include_coaching: bool = True,
) -> dict[str, Any]:
    """Count, time, distance, ascent and load per period and sport. A session that was
    recorded twice counts once (``second_records``)."""
    t = activity_unified
    rows = []
    second = second_records(engine, window.start, window.end)
    with engine.connect() as conn:
        for r in conn.execute(
            select(
                t.c.local_date,
                t.c.sport,
                qs.activity_column("moving_s"),
                t.c.distance_m,
                t.c.ascent_m,
                t.c.training_load,
                t.c.kind,
            ).where(t.c.local_date.between(window.start, window.end), t.c.group_id.not_in(second))
        ):
            rows.append(r)
    buckets: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: {"count": 0, "moving_s": 0.0, "distance_m": 0.0, "ascent_m": 0.0, "load": 0.0}
    )
    for d, sport, moving, dist, ascent, load, kind in rows:
        if kind == "coaching" and not include_coaching:
            continue
        category = "coaching" if kind == "coaching" else sport if by == "sport" else "all"
        key = (str(qs.bucket(d, granularity)), category)
        b = buckets[key]
        b["count"] += 1
        b["moving_s"] += moving or 0
        b["distance_m"] += dist or 0
        b["ascent_m"] += ascent or 0
        b["load"] += load or 0
    out = [
        {"period": p, by: s, **{k: round(v, 1) for k, v in vals.items()}}
        for (p, s), vals in sorted(buckets.items())
    ]
    totals: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in out:
        for k in ("count", "moving_s", "distance_m", "ascent_m", "load"):
            totals[row[by]][k] += row[k]
    return {"buckets": out, "totals": {s: dict(v) for s, v in totals.items()}}


def fitness(engine: Engine, window: Window) -> dict[str, Any]:
    """Markers over time, as change points: a value is listed when it differs from the
    previous one. Thresholds come from the zone history (LTHR, FTP)."""
    values = qs.daily_values(engine, list(FITNESS_METRICS), window)
    markers: dict[str, list[dict]] = {}
    for metric, by_day in values.items():
        changes, previous = [], None
        for d in sorted(by_day):
            if by_day[d] != previous:
                changes.append({"date": str(d), "value": round(by_day[d], 2)})
                previous = by_day[d]
        if changes:
            markers[metric] = changes
    with engine.connect() as conn:
        zones = conn.execute(
            select(
                zone_set.c.kind,
                zone_set.c.sport,
                zone_set.c.valid_from,
                zone_set.c.threshold,
                zone_set.c.source,
            )
            .where(
                zone_set.c.kind.in_(("hr", "power")),
                zone_set.c.threshold.is_not(None),
                zone_set.c.valid_from <= window.end,
            )
            .order_by(zone_set.c.valid_from)
        ).all()
    thresholds: dict[str, list[dict]] = defaultdict(list)
    for kind, sport, valid_from, threshold, source in zones:
        name = f"{'lthr' if kind == 'hr' else 'ftp'}.{sport}"
        if not thresholds[name] or thresholds[name][-1]["value"] != threshold:
            thresholds[name].append({"date": str(valid_from), "value": threshold, "source": source})
    return {"markers": markers, "thresholds": dict(thresholds)}


# Sport names that mean a whole family for the power curve (``plan.family``).
_POWER_FAMILIES = {"cycl": "ride", "ride": "ride", "bike": "ride", "run": "run"}


# The best efforts of one stream, by stream file (a rewritten one counts again), column and
# targets, oldest first. A new activity then costs only its own stream: without this every
# sync made the start page read a year of streams again (#931).
_STREAM_BESTS: dict[tuple[str, int, int, str, tuple], tuple[float | None, ...] | None] = {}
_STREAM_BESTS_KEPT = 20_000
_STREAM_BESTS_LOCK = threading.Lock()


def _stream_bests(
    parquet: ParquetStore, stream_key: str, column: str, targets: tuple
) -> tuple[float | None, ...] | None:
    """The best of one stream for each of ``targets``: average watts per duration
    (``power``) or seconds per distance (``dist``). None without a stream or without the
    column. The lock is held for one stream at a time, so pages that need the same efforts
    share the work."""
    path = parquet.stream_path(stream_key)
    try:
        file = path.stat()
    except FileNotFoundError:
        return None
    key = (str(path), file.st_mtime_ns, file.st_size, column, tuple(targets))
    with _STREAM_BESTS_LOCK:
        if key in _STREAM_BESTS:
            return _STREAM_BESTS[key]
        table = parquet.read_stream(stream_key, ["t", column])
        found = _bests_of(table, column, targets) if column in table.column_names else None
        while len(_STREAM_BESTS) >= _STREAM_BESTS_KEPT:
            del _STREAM_BESTS[next(iter(_STREAM_BESTS))]
        _STREAM_BESTS[key] = found
        return found


def _bests_of(table, column: str, targets: tuple) -> tuple[float | None, ...] | None:
    if column == "power":
        power = _per_second(table)
        return tuple(_best_rolling_mean(power, seconds) for seconds in targets)
    dist = table.column("dist").to_pylist()
    pairs = [(s, d) for s, d in zip(_seconds(table), dist, strict=True) if d is not None]
    if len(pairs) < 2:
        return None
    pieces = _running_pieces(pairs)
    return tuple(
        min((f for piece in pieces if (f := _fastest(piece, target)) is not None), default=None)
        for target in targets
    )


def _seconds(table) -> list[float]:
    """A stream's times as ``datetime.timestamp()`` gives them (whole microseconds), without
    making a datetime for every second of the workout."""
    micros = table.column("t").cast(pa.timestamp("us", tz="UTC")).cast(pa.int64())
    return [v / 1_000_000 for v in micros.to_pylist()]


def power_curve(
    engine: Engine,
    parquet: ParquetStore,
    window: Window,
    *,
    sport: str | None = None,
    durations: tuple[int, ...] = CURVE_DURATIONS,
) -> dict[str, Any]:
    """Best average power for each duration across activities with a power stream."""
    t = activity_unified
    where = [t.c.local_date.between(window.start, window.end), t.c.stream_key.is_not(None)]
    family = _POWER_FAMILIES.get(sport or "")
    if sport and family is None:
        where.append(t.c.sport.ilike(f"%{sport}%"))
    with engine.connect() as conn:
        candidates = conn.execute(
            select(t.c.group_id, t.c.local_date, t.c.name, t.c.sport, t.c.stream_key).where(
                and_(*where)
            )
        ).all()
    if family is not None:
        # By sport family, so road, virtual (Zwift), gravel and MTB rides all count and
        # running power never lands in a cycling curve.
        candidates = [c for c in candidates if plan_family(c.sport) == family]
    best: dict[int, dict[str, Any]] = {}
    used = 0
    for group_id, day, name, sport_name, key in candidates:
        found = _stream_bests(parquet, key, "power", durations)
        if found is None:
            continue
        used += 1
        for seconds, avg in zip(durations, found, strict=True):
            if avg is not None and avg > best.get(seconds, {}).get("watts", -1):
                best[seconds] = {
                    "watts": round(avg, 1),
                    "activity": group_id,
                    "date": str(day),
                    "name": name,
                    "sport": sport_name,
                }
    return {
        "activities_with_power": used,
        "curve": [{"seconds": s, **best[s]} for s in durations if s in best],
    }


def _per_second(table) -> list[float]:
    """Power resampled to 1 Hz (gaps count as 0 W, as recording pauses do)."""
    times = _seconds(table)
    watts = table.column("power").to_pylist()
    if not times:
        return []
    start = int(times[0])
    out = [0.0] * (int(times[-1]) - start + 1)
    for ts, w in zip(times, watts, strict=True):
        if w is not None:
            out[int(ts) - start] = float(w)
    return out


def _best_rolling_mean(values: list[float], window: int) -> float | None:
    if len(values) < window:
        return None
    total = sum(values[:window])
    best = total
    for i in range(window, len(values)):
        total += values[i] - values[i - window]
        best = max(best, total)
    return best / window


def period_digest(engine: Engine, window: Window, previous: Window | None) -> dict[str, Any]:
    """Totals per sport plus sleep, recovery and body averages, with deltas."""
    keys = [
        "sleep.score",
        "sleep.duration",
        "hrv.night_avg",
        "hr.resting",
        "recovery.readiness",
        "daily.steps",
        "body.weight",
    ]

    def summarise(w: Window) -> dict[str, Any]:
        vol = volume(engine, w, granularity="year", by="sport")["totals"]
        avg = {m: v.get("mean") for m, v in qs.stats(engine, keys, w).items()}
        return {"by_sport": vol, "averages": avg}

    now = summarise(window)
    result: dict[str, Any] = {"period": now}
    if previous:
        before = summarise(previous)
        result["previous"] = before
        result["delta"] = {
            m: round(now["averages"][m] - before["averages"][m], 3)
            for m in keys
            if now["averages"].get(m) is not None and before["averages"].get(m) is not None
        }
    return result


def intraday(
    parquet: ParquetStore,
    day: date,
    timezone: str,
    *,
    metrics: list[str] | None = None,
    resample_min: int = 5,
) -> dict[str, Any]:
    """Wellness samples of one local day, averaged per ``resample_min`` minutes."""
    tz = ZoneInfo(timezone)
    start = datetime.combine(day, time(), tzinfo=tz).astimezone(UTC)
    end = start + timedelta(days=1)
    files = parquet.wellness_files(start, end)  # not all ~70,000 files: those of this day
    if not files:
        return {"columns": [], "rows": []}
    dataset = pads.dataset([str(f) for f in files], format="parquet")
    flt = (pc.field("ts") >= start) & (pc.field("ts") < end)
    if metrics:
        flt = flt & pc.field("metric").isin(metrics)
    table = dataset.to_table(filter=flt, columns=["ts", "metric", "value"])
    buckets: dict[tuple[int, str], list[float]] = defaultdict(list)
    seen: set[tuple] = set()
    for ts, metric, value in zip(
        table.column("ts").to_pylist(),
        table.column("metric").to_pylist(),
        table.column("value").to_pylist(),
        strict=True,
    ):
        if (ts, metric) in seen:  # the same sample from two copies of a file
            continue
        seen.add((ts, metric))
        slot = int((ts - start).total_seconds() // (resample_min * 60))
        buckets[(slot, metric)].append(value)
    names = sorted({m for _, m in buckets})
    slots = sorted({s for s, _ in buckets})
    rows = []
    for s in slots:
        local = (start + timedelta(minutes=s * resample_min)).astimezone(tz)
        # Data contract (MCP and portal): the slot key keeps seconds; displays trim them.
        row: list[Any] = [local.strftime("%H:%M:%S")]
        for m in names:
            vals = buckets.get((s, m))
            row.append(round(sum(vals) / len(vals), 1) if vals else None)
        rows.append(row)
    return {"columns": ["time", *names], "rows": rows, "resample_minutes": resample_min}


def pace_curve(
    engine: Engine,
    parquet: ParquetStore,
    window: Window,
    *,
    sport: str = "run",
    distances: tuple[float, ...] = BEST_DISTANCES,
) -> dict[str, Any]:
    """Fastest time over each distance within any activity (from the distance stream)."""
    t = activity_unified
    where = [
        t.c.local_date.between(window.start, window.end),
        t.c.stream_key.is_not(None),
        t.c.sport.ilike(f"%{sport}%"),
    ]
    with engine.connect() as conn:
        candidates = conn.execute(
            select(t.c.group_id, t.c.local_date, t.c.name, t.c.sport, t.c.stream_key).where(
                and_(*where)
            )
        ).all()
    best: dict[float, dict[str, Any]] = {}
    used = 0
    for group_id, day, name, kind, key in candidates:
        found = _stream_bests(parquet, key, "dist", distances)
        if found is None:
            continue
        used += 1
        for target, fastest in zip(distances, found, strict=True):
            if fastest is not None and fastest < best.get(target, {}).get("seconds", float("inf")):
                best[target] = {
                    "seconds": round(fastest, 1),
                    "activity": group_id,
                    "date": str(day),
                    "name": name,
                    "sport": kind,
                }
    return {
        "activities_with_distance": used,
        "curve": [{"distance_m": d, **best[d]} for d in distances if d in best],
    }


def _running_pieces(pairs: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """Cut out stretches where the average speed over NOT_RUNNING_S seconds is faster than
    running can be (see MAX_RUN_SPEED): a bike, car or train mid-activity. Single-sample GPS
    spikes don't reach that average, so real runs stay whole."""
    fast = [False] * len(pairs)
    j = 0
    for i in range(len(pairs)):
        j = max(j, i)
        while j < len(pairs) - 1 and pairs[j][0] - pairs[i][0] < NOT_RUNNING_S:
            j += 1
        if (
            pairs[j][0] - pairs[i][0] >= NOT_RUNNING_S
            and _speed(pairs[i], pairs[j]) > MAX_RUN_SPEED
        ):
            for k in range(i, j + 1):
                fast[k] = True
    pieces, current = [], []
    for pair, drop in zip(pairs, fast, strict=True):
        if drop:
            if len(current) > 1:
                pieces.append(current)
            current = []
        else:
            current.append(pair)
    if len(current) > 1:
        pieces.append(current)
    return pieces


def _speed(a: tuple[float, float], b: tuple[float, float]) -> float:
    dt = b[0] - a[0]
    return (b[1] - a[1]) / dt if dt > 0 else 0.0


def _fastest(pairs: list[tuple[float, float]], target: float) -> float | None:
    """Shortest time covering ``target`` metres (two pointers over time, distance)."""
    best = None
    start = 0
    for end in range(len(pairs)):
        while start < end and pairs[end][1] - pairs[start + 1][1] >= target:
            start += 1
        if pairs[end][1] - pairs[start][1] >= target:
            span = pairs[end][0] - pairs[start][0]
            if span > 0 and (best is None or span < best):
                best = span
    return best
