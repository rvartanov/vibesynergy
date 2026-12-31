"""Threshold values from a marked test or race (#84): deterministic code, one proposal each.

An activity with the purpose ``test`` or ``race`` (chosen, or the automatic mark of
``race_test_marks``) is read here. Which test it is follows from the sport and the laps:

- **FTP** (a ride test): a fixed share of the mean power over the test length. A lap (a
  workout step) of that length is the test itself; otherwise the best rolling mean of that
  length in the power stream.
- **CSS** (a swim test): from the long and the short all-out swim, (long - short) /
  (t_long - t_short), as seconds per 100 m. The times come from the laps (one per step).
- **LTHR and threshold pace** (a run test): from the lap of the test length, the average
  heart rate over its last part and the average pace over the whole lap.
- **Running power threshold** (a run test with running power, #327): a share of the mean
  power over the same lap as the pace. The share (``run_test.evaluation.power_pct``) comes
  from the method only; without it the run test gives no power threshold. The value is
  stored with the power source it was measured with (``power_source``): running power from
  different devices is not comparable.
- **Max HR** (any marked run or ride, a race too): the activity's highest heart rate when it
  is reliable and above the current value (the same margin as ``thresholds.signals``).

Lengths and distances come from the knowledge-base method (``workout_method``: the
templates ``ride_ftp_test``, ``run_test`` and ``swim_css_test``). The factor and the part of
the run test the knowledge base states only in words are in ``PROTOCOL`` below, in one
place, until the method holds them as values.

A test the plan split into steps is recorded as several laps (#317): the run test as its
first and last part, a swim in two laps. Consecutive laps with no break between them (no
warm-up, cool-down, rest or recovery lap, no gap or pause longer than ``hold_s``) that
together make the test length within the same tolerance (``step_match``, for a swim
``distance_match``) count as the test, when no single lap does. The run test's pace comes from
the whole run of laps; its LTHR from the last laps when they are exactly the heart-rate part,
else from the stream as for one lap. The FTP test reads the best mean of the power stream
anyway; the laps are only joined when there is no power stream.

Each value becomes a proposal (``athlete_threshold.propose_threshold``, method ``test`` or
``race``, the activity in its history); the athlete approves it on Zones & thresholds, as
any other proposal. Not enough data (no power, no laps of the test) gives no proposal and
the reason, also in plain words (``why``). ``evaluate`` only reads; ``propose`` writes;
``reevaluate`` runs after each sync for the newest test of each sport without a proposal.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import Engine, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import athlete_threshold, thresholds, workout_method
from vibesynergy.query.plan import family
from vibesynergy.store.parquet import ParquetStore
from vibesynergy.store.schema import activity_lap, activity_unified
from vibesynergy.store.schema import athlete_threshold as threshold_table


@dataclass(frozen=True)
class Protocol:
    """Fixed rules of the calculation. ``ftp_factor`` and ``run_lthr_last_min`` are only
    fallbacks: the method's ``evaluation`` values (``ride_ftp_test.evaluation.ftp_pct``,
    ``run_test.evaluation.lthr_last_minutes``) win when the method holds them."""

    ftp_factor: float = 0.95  # FTP = this share of the mean power over the test length
    run_lthr_last_min: float = 20  # LTHR: the mean heart rate over the last minutes of the test
    # A lap is the test's step when its length is within this share of the planned length.
    step_match: float = 0.05
    # A distance lap (the CSS swims) matches within this share of the planned distance.
    distance_match: float = 0.03
    # Share of a window that must hold samples before its mean counts.
    coverage: float = 0.9
    hold_s: float = 10  # a stream sample stands for at most this many seconds (smart recording)


PROTOCOL = Protocol()

TEMPLATES = {"bike": "ride_ftp_test", "run": "run_test", "swim": "swim_css_test"}
SPORT = {"ride": "bike", "run": "run", "swim": "swim"}
CALCULATED = "calculated"  # the history event of a proposal made here


# --- the protocol in use ------------------------------------------------------------------


def protocol(engine: Engine | None) -> dict[str, Any]:
    """Test lengths and distances from the knowledge-base method, with the fixed rules."""
    method = workout_method.load(engine)
    ride = method.values(TEMPLATES["bike"])
    run = method.values(TEMPLATES["run"])
    swim = workout_method.Values(TEMPLATES["swim"], method.values(TEMPLATES["swim"]))
    return {
        "ftp_minutes": float((ride.get("params") or {}).get("minutes") or 0) or None,
        "run_minutes": float((run.get("params") or {}).get("minutes") or 0) or None,
        "css_long_m": _metres(swim, "long_effort"),
        "css_short_m": _metres(swim, "short_effort"),
        **asdict(PROTOCOL),
        **_evaluation(ride, run),
        "method": {"slug": workout_method.SLUG, "version": method.version, "source": method.source},
    }


def _evaluation(ride: dict[str, Any], run: dict[str, Any]) -> dict[str, float]:
    """The method's evaluation values, where it holds them (else ``PROTOCOL`` stands)."""
    out: dict[str, float] = {}
    # Running power (#327): only from the method, no fallback in code.
    power_pct = (run.get("evaluation") or {}).get("power_pct")
    if power_pct and 0 < float(power_pct) <= 150:
        out["run_power_factor"] = float(power_pct) / 100
    ftp_pct = (ride.get("evaluation") or {}).get("ftp_pct")
    if ftp_pct and 0 < float(ftp_pct) <= 100:
        out["ftp_factor"] = float(ftp_pct) / 100
    last = (run.get("evaluation") or {}).get("lthr_last_minutes")
    if last and float(last) > 0:
        out["run_lthr_last_min"] = float(last)
    return out


def _metres(values: workout_method.Values, step: str) -> float | None:
    try:
        return float(values.metres(step))
    except ValueError:
        return None


# --- reading the activity -----------------------------------------------------------------


def _activity(engine: Engine, group_id: str) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = (
            conn.execute(select(activity_unified).where(activity_unified.c.group_id == group_id))
            .mappings()
            .first()
        )
    return dict(row) if row else None


def _laps(engine: Engine, activity: dict[str, Any]) -> list[dict[str, Any]]:
    """The laps of the first source that has them (Garmin first), with their start."""
    refs = sorted(
        (str(r) for r in activity.get("sources") or [] if ":" in str(r)),
        key=lambda r: not r.startswith("garmin:"),
    )
    with engine.connect() as conn:
        for ref in refs:
            source, source_id = ref.split(":", 1)
            rows = [
                dict(r)
                for r in conn.execute(
                    select(activity_lap)
                    .where(
                        activity_lap.c.source == source,
                        activity_lap.c.activity_source_id == source_id,
                    )
                    .order_by(activity_lap.c.lap_index)
                ).mappings()
            ]
            if rows:
                return _with_offsets(rows, activity.get("start_utc"))
    return []


def _comparable(a: Any, b: Any) -> bool:
    """Both datetimes, both with or both without a zone."""
    return (
        isinstance(a, datetime)
        and isinstance(b, datetime)
        and (a.tzinfo is None) == (b.tzinfo is None)
    )


def _with_offsets(rows: list[dict[str, Any]], start: datetime | None) -> list[dict[str, Any]]:
    """Each lap's start and length in seconds from the activity's start."""
    out = []
    at = 0.0
    for row in rows:
        seconds = float(row.get("elapsed_s") or row.get("moving_s") or 0)
        begin = row.get("start_utc")
        if (
            isinstance(begin, datetime)
            and isinstance(start, datetime)
            and _comparable(start, begin)
        ):
            at = max(0.0, (begin - start).total_seconds())
        out.append(
            {
                "index": row["lap_index"],
                "start_s": at,
                "seconds": seconds,
                "distance_m": float(row.get("distance_m") or 0),
                "moving_s": float(row.get("moving_s") or seconds),
                "avg_hr": row.get("avg_hr"),
                "avg_power": row.get("avg_power"),
                "intensity": str((row.get("extra") or {}).get("intensityType") or "").upper()
                or None,
            }
        )
        at += seconds
    return out


def _stream(parquet: ParquetStore | None, activity: dict[str, Any]) -> dict[str, list] | None:
    """``{"t": seconds from the activity's start, channel: values}``, or None."""
    key = activity.get("stream_key")
    if parquet is None or not key or not parquet.stream_path(key).exists():
        return None
    table = parquet.read_stream(key)
    times = table.column("t").to_pylist()
    if not times:
        return None
    start = activity.get("start_utc")
    zero = start if _comparable(start, times[0]) else times[0]
    out: dict[str, list] = {"t": [(t - zero).total_seconds() for t in times]}
    for name in ("power", "hr"):
        if name in table.column_names:
            out[name] = table.column(name).to_pylist()
    return out


# --- stream arithmetic --------------------------------------------------------------------


def grid(times: list[float], values: list[float | None], hold: float) -> list[float | None]:
    """One value per second: each sample holds until the next one, at most ``hold`` s."""
    if not times:
        return []
    size = math.floor(max(times)) + 1
    out: list[float | None] = [None] * max(size, 0)
    for i, (at, value) in enumerate(zip(times, values, strict=False)):
        if value is None or at < 0 or (isinstance(value, float) and math.isnan(value)):
            continue
        until = times[i + 1] if i + 1 < len(times) else at + 1
        stop = min(until, at + hold)
        for second in range(math.ceil(at), max(math.ceil(stop), math.ceil(at) + 1)):
            if 0 <= second < size:
                out[second] = float(value)
    return out


def best_mean(series: list[float | None], window: int, coverage: float) -> dict | None:
    """The highest mean over ``window`` seconds (a missing second counts as 0, and a window
    needs ``coverage`` of its seconds measured): ``{"value", "start_s"}``."""
    if window <= 0 or len(series) < window:
        return None
    sums = [0.0]
    counts = [0]
    for value in series:
        sums.append(sums[-1] + (value or 0.0))
        counts.append(counts[-1] + (value is not None))
    best = None
    for start in range(0, len(series) - window + 1):
        if counts[start + window] - counts[start] < coverage * window:
            continue
        mean = (sums[start + window] - sums[start]) / window
        if best is None or mean > best["value"]:
            best = {"value": mean, "start_s": start}
    return best


def mean_between(
    series: list[float | None], start: float, end: float, coverage: float
) -> float | None:
    """The mean of the measured seconds in [start, end), when enough of them are measured."""
    lo, hi = max(0, round(start)), min(len(series), round(end))
    values = [v for v in series[lo:hi] if v is not None]
    if hi <= lo or len(values) < coverage * (hi - lo):
        return None
    return sum(values) / len(values)


def _matching(laps: list[dict], seconds: float, share: float) -> list[dict]:
    """The laps of the test length (a warm-up, cool-down, rest or recovery lap is never the
    test, whatever its length)."""
    return [
        lap
        for lap in laps
        if lap["seconds"]
        and lap.get("intensity") not in NOT_EFFORT
        and abs(lap["seconds"] - seconds) <= share * seconds
    ]


def _distance_laps(laps: list[dict], metres: float, share: float) -> list[dict]:
    return [
        lap
        for lap in laps
        if lap["distance_m"]
        and lap["seconds"]
        and lap.get("intensity") not in NOT_EFFORT
        and abs(lap["distance_m"] - metres) <= share * metres
    ]


# --- a test recorded as several laps (#317) ------------------------------------------------

# The lap kinds a device writes for the parts around an effort (Garmin's ``intensityType``).
# A lap of one of these kinds is never part of a test: it is a break between efforts.
NOT_EFFORT = frozenset({"WARMUP", "COOLDOWN", "REST", "RECOVERY"})


def _effort(lap: dict, need: str, hold: float) -> bool:
    """A lap that may be part of a test: not a warm-up, cool-down, rest or recovery lap, with
    ``need`` (distance or power) measured, and no pause in it longer than ``hold``."""
    if lap.get("intensity") in NOT_EFFORT or not lap["seconds"] or not lap.get(need):
        return False
    return lap["seconds"] - float(lap.get("moving_s") or lap["seconds"]) <= hold


def _chains(
    laps: list[dict], total: float, share: float, measure: str, need: str, hold: float
) -> list[dict]:
    """Two or more consecutive effort laps with no break between them (a gap of at most
    ``hold`` seconds) whose ``measure`` (seconds or metres) adds up to ``total`` within
    ``share``: a test the plan split into steps, each step a lap. Each is returned as one
    lap (``_joined``)."""
    out = []
    for first in range(len(laps)):
        chain: list[dict] = []
        size = 0.0
        for lap in laps[first:]:
            if not _effort(lap, need, hold):
                break
            if chain:
                end = chain[-1]["start_s"] + chain[-1]["seconds"]
                if lap["start_s"] - end > hold:
                    break
            chain.append(lap)
            size += float(lap[measure])
            if len(chain) >= 2 and abs(size - total) <= share * total:
                out.append(_joined(chain))
            if size > total * (1 + share):
                break
    return out


def _weighted(parts: list[dict], key: str) -> float | None:
    """The time-weighted mean of ``key`` over the laps, or None when a lap lacks it."""
    if any(not p.get(key) for p in parts):
        return None
    seconds = sum(p["seconds"] for p in parts)
    return sum(float(p[key]) * p["seconds"] for p in parts) / seconds if seconds else None


def _joined(parts: list[dict]) -> dict:
    """Consecutive laps as one: from the first lap's start, their summed length and
    distance, time-weighted heart rate and power; ``parts`` keeps the laps."""
    return {
        "index": parts[0]["index"],
        "laps": [p["index"] for p in parts],
        "parts": list(parts),
        "start_s": parts[0]["start_s"],
        "seconds": sum(p["seconds"] for p in parts),
        "distance_m": sum(p["distance_m"] for p in parts),
        "avg_hr": _weighted(parts, "avg_hr"),
        "avg_power": _weighted(parts, "avg_power"),
    }


def _lap_basis(lap: dict) -> dict[str, Any]:
    if lap.get("laps"):
        return {"from": "laps", "laps": lap["laps"], "seconds": round(lap["seconds"])}
    return {"from": "lap", "lap": lap["index"], "seconds": round(lap["seconds"])}


def _last_laps_hr(lap: dict, seconds: float, share: float) -> float | None:
    """The heart rate of the last ``seconds`` of a test of several laps, from the laps
    themselves when the last laps make exactly that part (within ``share``)."""
    tail: list[dict] = []
    for part in reversed(lap.get("parts") or []):
        tail.insert(0, part)
        size = sum(p["seconds"] for p in tail)
        if abs(size - seconds) <= share * seconds:
            return _weighted(tail, "avg_hr")
        if size > seconds:
            return None
    return None


# --- the calculations ---------------------------------------------------------------------

# Each reason without a value, in plain words: what the athlete reads (the mail after a
# test, the activity page, the AI coach's context). Translated in the portal catalogue.
WHY = {
    "no_protocol": "the test method in the knowledge base does not give the test length",
    "no_laps": "the activity has no laps, so the test part cannot be found",
    "no_test_lap": "no lap, or run of laps without a break, has the length of the test",
    "no_test_laps": "no laps of the two test distances were found",
    "no_power": "the ride has no power data",
    "no_run_power": "the run has no running power data",
    "no_power_method": "the method in the knowledge base does not say how running power is set",
    "too_short": "the ride is shorter than the test",
    "times_do_not_fit": "the times of the two swims do not fit together",
    "no_heart_rate": "there is no heart rate for the last part of the test",
    "no_distance": "the test part has no distance",
    "out_of_range": "the result is outside the possible range, so it is not trusted",
    "same_as_current": "the result is the same as your current value",
    "not_higher": "the highest heart rate is not above your current maximum",
    "not_reliable": "the highest heart rate looks like a measuring error",
    "not_marked": "the activity is not marked as a test or race",
    "sport_without_thresholds": "this sport has no thresholds",
    "older_than_current": "your current value was set after this test",
}


def _missing(metric: str, reason: str, **detail: Any) -> dict[str, Any]:
    return {"metric": metric, "reason": reason, "why": WHY.get(reason, reason), **detail}


def ftp_from(power: float, proto: dict[str, Any]) -> int:
    """FTP from the mean power over the test length."""
    return round(power * proto["ftp_factor"])


def css_from(long_s: float, short_s: float, proto: dict[str, Any]) -> float | None:
    """CSS (seconds per 100 m) from the times of the two all-out swims; None when they do not
    fit together."""
    if long_s <= short_s:
        return None
    return round((long_s - short_s) / (proto["css_long_m"] - proto["css_short_m"]) * 100, 1)


def ftp(laps: list[dict], stream: dict | None, proto: dict[str, Any]) -> dict[str, Any]:
    """FTP from a ride test: the test lap's mean power, else the best rolling mean."""
    minutes = proto.get("ftp_minutes")
    if not minutes:
        return _missing("ftp", "no_protocol")
    seconds = minutes * 60
    steps = [lap for lap in _matching(laps, seconds, proto["step_match"]) if lap["avg_power"]]
    power = (stream or {}).get("power")
    has_stream = bool(power and any(v for v in power))
    if not steps and not has_stream:
        # No power stream to search: a test the plan split into laps (#317) still counts.
        steps = _chains(laps, seconds, proto["step_match"], "seconds", "avg_power", proto["hold_s"])
    if steps:
        lap = max(steps, key=lambda item: float(item["avg_power"]))
        mean = float(lap["avg_power"])
        basis = _lap_basis(lap)
    else:
        if not has_stream:
            return _missing("ftp", "no_power")
        series = grid(stream["t"], power, proto["hold_s"])  # type: ignore[index]
        found = best_mean(series, int(seconds), proto["coverage"])
        if found is None:
            return _missing("ftp", "too_short", minutes=minutes)
        mean = found["value"]
        basis = {"from": "stream", "start_s": found["start_s"], "seconds": int(seconds)}
    return {
        "metric": "ftp",
        "value": ftp_from(mean, proto),
        "unit": "W",
        "basis": {**basis, "mean_power": round(mean, 1), "factor": proto["ftp_factor"]},
    }


def css(laps: list[dict], proto: dict[str, Any]) -> dict[str, Any]:
    """CSS from the long and the short all-out swim (the fastest lap of each distance)."""
    long_m, short_m = proto.get("css_long_m"), proto.get("css_short_m")
    if not long_m or not short_m or long_m <= short_m:
        return _missing("css", "no_protocol")
    if not laps:
        return _missing("css", "no_laps")
    share, hold = proto["distance_match"], proto["hold_s"]
    # One lap per swim; else consecutive laps without a break (a swim split into laps, #317).
    longs = _distance_laps(laps, long_m, share) or _chains(
        laps, long_m, share, "distance_m", "distance_m", hold
    )
    shorts = _distance_laps(laps, short_m, share) or _chains(
        laps, short_m, share, "distance_m", "distance_m", hold
    )
    if not longs or not shorts:
        return _missing("css", "no_test_laps", long_m=long_m, short_m=short_m)
    t_long = min(longs, key=lambda lap: lap["seconds"] / lap["distance_m"])
    t_short = min(shorts, key=lambda lap: lap["seconds"] / lap["distance_m"])
    # Each time at the planned distance (a pool's length can make a lap a few metres off).
    long_s = t_long["seconds"] * long_m / t_long["distance_m"]
    short_s = t_short["seconds"] * short_m / t_short["distance_m"]
    if (per_100 := css_from(long_s, short_s, proto)) is None:
        return _missing("css", "times_do_not_fit")
    return {
        "metric": "css",
        "value": per_100,
        "unit": "s/100m",
        "basis": {
            "from": "laps",
            "long": {**_swim_laps(t_long), "metres": long_m, "seconds": round(long_s, 1)},
            "short": {**_swim_laps(t_short), "metres": short_m, "seconds": round(short_s, 1)},
        },
    }


def _swim_laps(lap: dict) -> dict[str, Any]:
    return {"laps": lap["laps"]} if lap.get("laps") else {"lap": lap["index"]}


def run_test(laps: list[dict], stream: dict | None, proto: dict[str, Any]) -> list[dict[str, Any]]:
    """LTHR (mean HR over the last part of the test lap) and threshold pace (its mean pace)."""
    minutes = proto.get("run_minutes")
    if not minutes:
        return [_missing("lthr", "no_protocol"), _missing("threshold_pace", "no_protocol")]
    seconds = minutes * 60
    steps = _matching(laps, seconds, proto["step_match"]) or _chains(
        laps, seconds, proto["step_match"], "seconds", "distance_m", proto["hold_s"]
    )
    if not steps:
        reason = "no_laps" if not laps else "no_test_lap"
        return [
            _missing("lthr", reason, minutes=minutes),
            _missing("threshold_pace", reason, minutes=minutes),
        ]
    # The fastest lap (or run of laps) of the test length is the test.
    lap = max(
        steps, key=lambda item: (item["distance_m"] / item["seconds"]) if item["seconds"] else 0
    )
    out: list[dict[str, Any]] = []
    basis = _lap_basis(lap)
    hr = (stream or {}).get("hr")
    last = min(proto["run_lthr_last_min"] * 60, lap["seconds"])
    # A test of several laps whose last laps are exactly the heart-rate part: from those laps.
    mean_hr = _last_laps_hr(lap, last, proto["step_match"])
    hr_from = "laps" if mean_hr is not None else "stream"
    if mean_hr is None and hr and any(v for v in hr):
        series = grid(stream["t"], hr, proto["hold_s"])  # type: ignore[index]
        end = lap["start_s"] + lap["seconds"]
        mean_hr = mean_between(series, end - last, end, proto["coverage"])
    if mean_hr is None:
        out.append(_missing("lthr", "no_heart_rate"))
    else:
        out.append(
            {
                "metric": "lthr",
                "value": round(mean_hr),
                "unit": "bpm",
                "basis": {
                    **basis,
                    "last_seconds": round(last),
                    "mean_hr": round(mean_hr, 1),
                    "hr_from": hr_from,
                },
            }
        )
    if lap["distance_m"] > 0:
        pace = lap["seconds"] / lap["distance_m"] * 1000
        out.append(
            {
                "metric": "threshold_pace",
                "value": round(pace, 1),
                "unit": "s/km",
                "basis": {**basis, "metres": round(lap["distance_m"])},
            }
        )
    else:
        out.append(_missing("threshold_pace", "no_distance"))
    out.append(_run_power(lap, basis, stream, proto))
    return out


def _run_power(
    lap: dict, basis: dict[str, Any], stream: dict | None, proto: dict[str, Any]
) -> dict[str, Any]:
    """The running power threshold (#327): the method's share of the mean power over the
    same lap (or run of laps) as the pace; from the stream when it has power, else the laps."""
    factor = proto.get("run_power_factor")
    if not factor:
        return _missing("threshold_power", "no_power_method")
    power = (stream or {}).get("power")
    mean = None
    power_from = "stream"
    if power and any(v for v in power):
        series = grid(stream["t"], power, proto["hold_s"])  # type: ignore[index]
        mean = mean_between(
            series, lap["start_s"], lap["start_s"] + lap["seconds"], proto["coverage"]
        )
    if mean is None and lap.get("avg_power"):
        mean, power_from = float(lap["avg_power"]), "laps"
    if not mean:
        return _missing("threshold_power", "no_run_power")
    return {
        "metric": "threshold_power",
        "value": round(mean * factor),
        "unit": "W",
        "basis": {
            **basis,
            "mean_power": round(mean, 1),
            "factor": factor,
            "power_from": power_from,
        },
    }


def max_hr(activity: dict[str, Any], current: float | None) -> dict[str, Any]:
    """The activity's highest heart rate, when reliable and above the current max HR."""
    value = activity.get("max_hr")
    low, high = thresholds.RANGES["max_hr"]
    if not value:
        return _missing("max_hr", "no_heart_rate")
    if not low <= float(value) <= min(high, 220):
        return _missing("max_hr", "not_reliable")
    if current is not None and float(value) <= current + thresholds.MAX_HR_MARGIN:
        return _missing("max_hr", "not_higher", current=current)
    return {
        "metric": "max_hr",
        "value": round(float(value)),
        "unit": "bpm",
        "basis": {"from": "activity"},
    }


# --- one activity -------------------------------------------------------------------------


def evaluate(engine: Engine, parquet: ParquetStore | None, activity_id: str) -> dict[str, Any]:
    """What a marked test or race gives, without writing: ``values`` (each a would-be
    proposal) and ``missing`` (each metric without one, with the reason)."""
    activity = _activity(engine, activity_id)
    if activity is None:
        raise LookupError("activity not found")
    purpose = activity.get("purpose")
    sport = SPORT.get(family(activity.get("sport")) or "")
    out: dict[str, Any] = {
        "activity_id": activity_id,
        "date": activity["local_date"].isoformat()
        if isinstance(activity.get("local_date"), date)
        else activity.get("local_date"),
        "name": activity.get("name"),
        "purpose": purpose,
        "sport": sport,
        "test": None,
        "values": [],
        "missing": [],
    }
    if purpose not in ("test", "race"):
        out["missing"].append(_missing("*", "not_marked"))
        return out
    if sport is None:
        out["missing"].append(_missing("*", "sport_without_thresholds"))
        return out
    proto = protocol(engine)
    out["protocol"] = proto
    current = thresholds.current_values(engine).get(sport) or {}
    found: list[dict[str, Any]] = []
    if purpose == "test":
        laps = _laps(engine, activity)
        stream = _stream(parquet, activity) if sport in ("bike", "run") else None
        if sport == "bike":
            out["test"] = "ftp"
            found.append(ftp(laps, stream, proto))
        elif sport == "run":
            out["test"] = "run_threshold"
            found.extend(run_test(laps, stream, proto))
        else:
            out["test"] = "css"
            found.append(css(laps, proto))
    if sport in ("bike", "run"):
        # Which device measured the power (#327): kept with a power threshold.
        out["power_source"] = thresholds.power_source(engine, activity)
        have = current.get("max_hr")
        found.append(max_hr(activity, float(have["value"]) if have else None))
    for item in found:
        if "value" not in item:
            out["missing"].append(item)
            continue
        try:
            thresholds.validate(sport, item["metric"], item["value"])
        except ValueError:
            out["missing"].append(_missing(item["metric"], "out_of_range", value=item["value"]))
            continue
        have = current.get(item["metric"])
        if have is not None and thresholds._same(item["metric"], have["value"], item["value"]):
            out["missing"].append(_missing(item["metric"], "same_as_current", value=item["value"]))
            continue
        item["current"] = have["value"] if have else None
        if item["metric"] in thresholds.POWER_METRICS:
            item["power_source"] = out.get("power_source")
        out["values"].append(item)
    return out


def _calculated_rows(engine: Engine, activity_id: str, events=(CALCULATED,)) -> list[dict]:
    """The ledger rows calculated from this activity (``events``: also the AI coach's own
    proposals from it, ``coach_proposal``)."""
    out = []
    with engine.connect() as conn:
        for row in conn.execute(select(threshold_table)).mappings():
            history = row["history"] or []
            if any(
                isinstance(e, dict)
                and e.get("event") in events
                and e.get("activity_id") == activity_id
                for e in history
            ):
                out.append(dict(row))
    return out


def propose(
    engine: Engine,
    parquet: ParquetStore | None,
    activity_id: str,
    *,
    newer_than_current: bool = False,
) -> dict[str, Any]:
    """Evaluate and store each value as a proposal (once per activity and metric, whatever
    became of it: an approved or dismissed proposal is never made again). With
    ``newer_than_current`` (the sweep after a sync) a metric whose current value was set on
    or after the test's day gets no proposal: the athlete chose a value after the test."""
    result = evaluate(engine, parquet, activity_id)
    if not result["values"]:
        result["proposed"] = []
        return result
    done = {
        (r["sport"], r["metric"])
        for r in _calculated_rows(engine, activity_id, (CALCULATED, "coach_proposal"))
    }
    proposed = []
    method = "race" if result["purpose"] == "race" else "test"
    when = date.fromisoformat(result["date"]) if result.get("date") else None
    current = thresholds.current_values(engine).get(result["sport"]) or {}
    keep = []
    for item in result["values"]:
        if (result["sport"], item["metric"]) in done:
            item["already_proposed"] = True
            keep.append(item)
            continue
        set_on = _day((current.get(item["metric"]) or {}).get("date_set"))
        if newer_than_current and when and set_on and set_on >= when:
            result["missing"].append(
                _missing(item["metric"], "older_than_current", value=item["value"])
            )
            continue
        keep.append(item)
        row = athlete_threshold.propose_threshold(
            engine,
            sport=result["sport"],
            metric=item["metric"],
            value=float(item["value"]),
            unit=item["unit"],
            method=method,
            date_set=when,
            source_device=item.get("power_source"),
            history=[
                {
                    "event": CALCULATED,
                    "activity_id": activity_id,
                    "test": result["test"] or method,
                    "basis": item["basis"],
                }
            ],
        )
        item["proposal_id"] = row["id"]
        proposed.append(row["id"])
    result["values"] = keep
    result["proposed"] = proposed
    return result


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def reevaluate(engine: Engine, parquet: ParquetStore | None) -> list[int]:
    """After each sync: the newest test of each sport that never gave a proposal is
    evaluated again (#317), so a test the evaluation could not read before (a test recorded
    as several laps) gets its proposal once the evaluation can. Idempotent: a test that gave
    proposals is left alone, a metric is proposed once per activity, and a value the athlete
    set on or after the test's day is not proposed over. Only the newest test per sport: an
    older test would propose an outdated value."""
    newest: dict[str, dict[str, Any]] = {}
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                activity_unified.c.group_id,
                activity_unified.c.sport,
                activity_unified.c.local_date,
                activity_unified.c.start_utc,
            ).where(activity_unified.c.purpose == "test")
        ).mappings()
        for row in rows:
            sport = SPORT.get(family(row["sport"]) or "")
            if sport is None:
                continue
            have = newest.get(sport)
            when = (row["local_date"], str(row["start_utc"] or ""))
            if have is None or when > have["when"]:
                newest[sport] = {"id": row["group_id"], "when": when}
    proposed: list[int] = []
    for item in newest.values():
        if _calculated_rows(engine, item["id"], (CALCULATED, "coach_proposal")):
            continue
        result = propose(engine, parquet, item["id"], newer_than_current=True)
        proposed.extend(result.get("proposed") or [])
    return proposed


def withdraw(engine: Engine, activity_id: str) -> list[int]:
    """The open proposals calculated from this activity are dismissed (its mark was removed)."""
    now = utc_now()
    ids = []
    for row in _calculated_rows(engine, activity_id):
        if row["status"] != "proposed":
            continue
        history = [
            *(row["history"] or []),
            {"at": now.isoformat(), "event": "withdrawn", "why": "unmarked"},
        ]
        with engine.begin() as conn:
            conn.execute(
                update(threshold_table)
                .where(threshold_table.c.id == row["id"])
                .values(status="dismissed", history=history, updated_at=now)
            )
        ids.append(row["id"])
    return ids


def follow_purpose(
    engine: Engine, parquet: ParquetStore | None, activity_id: str
) -> dict[str, Any]:
    """After a purpose change: a test or race proposes its values, anything else withdraws
    the open proposals it gave before."""
    activity = _activity(engine, activity_id)
    if activity is None:
        raise LookupError("activity not found")
    if activity.get("purpose") in ("test", "race"):
        return propose(engine, parquet, activity_id)
    return {"activity_id": activity_id, "withdrawn": withdraw(engine, activity_id)}


def sources_of(engine: Engine, activity_id: str) -> list[dict[str, Any]]:
    """The proposals, current and past values that came from this activity (the activity
    page says so)."""
    return [
        {
            "id": r["id"],
            "sport": thresholds.canonical(r["sport"], r["metric"])[0],
            "metric": thresholds.canonical(r["sport"], r["metric"])[1],
            "value": thresholds.stored_value(r),
            "unit": r["unit"],
            "status": r["status"],
        }
        for r in _calculated_rows(engine, activity_id)
    ]
