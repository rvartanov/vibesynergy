"""What an event turned out to be: its estimate before, its measured load after (#451).

An event that counts as load (a group training, a training you give, a ``tocht``) starts as
an estimate: the athlete's own setting for its series (``calendar_item.load``: light, moderate or
hard), else the kind's ``load`` in the KB article ``event-kinds``. Afterwards the activity
done that day is linked to the occurrence (nothing is stored: it is worked out when read)
and what was measured replaces the estimate in what is shown, and in what the next dates
start from:

- ``link``: the activity of the occurrence's day (or days) in the same sport, the one that
  overlaps the event's time best (else the longest). An event without a sport takes any
  activity of that day (a training you give prefers one marked as coaching). One activity
  is linked to one occurrence only.
- the measured result is VibeSynergy's own load of that activity (``training.own_loads``,
  nothing is counted twice: it already is in fitness and fatigue) with its RPE and Feel
  (``activity_effort``), whether recorded by the watch or entered by the athlete. A load per
  hour, else an RPE, gives a level through the thresholds of ``[learning]`` in
  ``event-kinds`` (``event_kinds.level_of``).
- an occurrence in the past without an activity is ``not_recorded``: the athlete adds a
  manual activity (Garmin, or VibeSynergy) and its RPE counts then.
- ``learned``: a repeating event of a kind in ``[learning] kinds`` starts its coming dates
  from the mean measured load of its last ``window`` done dates; the athlete's setting is
  only the start until a date has been done. A single event keeps its estimate.

``annotate`` adds this to the ``effect`` of event rows (``race_events.effect``): ``load`` is
the estimate in use, ``load_source`` says where it comes from (``kind``, ``override`` or
``series`` with ``learned_from`` dates) and ``outcome`` is the state of that date.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window
from vibesynergy.query import event_kinds, plan, race_series
from vibesynergy.store.schema import activity_unified

LOADS = event_kinds.LOADS
# The kinds that may carry the athlete's own setting (vocabulary; what they count for is in
# the KB article).
LOAD_KINDS = ("group_training", "coaching_session", "tocht")
# An event with a time but no length is taken to last this long when matching its activity.
ASSUMED_MINUTES = 60
# How many past dates of a series are looked at to find ``window`` done ones.
LOOKBACK_FACTOR = 3


def _day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _sport_of(row: dict[str, Any]) -> str | None:
    return (row.get("session") or {}).get("sport") or row.get("sport")


def _clock(value: Any) -> int | None:
    try:
        hour, minute = str(value or "").split(":")[:2]
        return int(hour) * 60 + int(minute)
    except ValueError:
        return None


def _span(row: dict[str, Any]) -> tuple[int, int] | None:
    """The minutes of the day an event takes (start, end), when it has a start time."""
    start = _clock(row.get("start_time"))
    if start is None:
        return None
    minutes = (row.get("session") or {}).get("duration_min") or row.get("duration_min")
    return start, start + int(minutes or ASSUMED_MINUTES)


def _activities(engine: Engine, first: date, last: date) -> dict[date, list[dict[str, Any]]]:
    t = activity_unified
    with engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(
                    t.c.group_id,
                    t.c.start_utc,
                    t.c.local_date,
                    t.c.tz_offset_s,
                    t.c.sport,
                    t.c.name,
                    t.c.kind,
                    t.c.elapsed_s,
                    t.c.moving_s,
                    t.c.sources,
                )
                .where(t.c.local_date.between(first, last))
                .order_by(t.c.start_utc)
            ).mappings()
        ]
    out: dict[date, list[dict[str, Any]]] = {}
    for r in rows:
        seconds = r["moving_s"] or r["elapsed_s"] or 0
        if seconds <= 0:
            continue
        start = r["start_utc"]
        local = (
            start + timedelta(seconds=r["tz_offset_s"] or 0)
            if isinstance(start, datetime)
            else None
        )
        r["from"] = local.hour * 60 + local.minute if local else None
        r["minutes"] = round(seconds / 60)
        out.setdefault(r["local_date"], []).append(r)
    return out


def _fits(activity: dict[str, Any], row: dict[str, Any]) -> bool:
    wanted = plan.family(_sport_of(row))
    return wanted is None or plan.family(activity["sport"]) == wanted


def _score(
    activity: dict[str, Any], row: dict[str, Any], single_day: bool
) -> tuple[int, int, int, int]:
    span = _span(row) if single_day else None
    overlap = 0
    if span is not None and activity["from"] is not None:
        overlap = max(
            0, min(span[1], activity["from"] + activity["minutes"]) - max(span[0], activity["from"])
        )
    coaching = int(row.get("kind") == "coaching_session" and activity.get("kind") == "coaching")
    return (int(overlap > 0), coaching, overlap, activity["minutes"])


def link(engine: Engine, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The activity of each occurrence (by its id): same sport, overlapping time best, else
    the day's longest; each activity goes to one occurrence only. An occurrence with none
    is not in the answer."""
    if not rows:
        return {}
    first = min(_day(r["date"]) for r in rows)
    last = max(_day(r.get("end_date") or r["date"]) for r in rows)
    by_day = _activities(engine, first, last)
    taken: set[str] = set()
    out: dict[str, dict[str, Any]] = {}
    for r in sorted(rows, key=lambda r: (_day(r["date"]), _clock(r.get("start_time")) or 0)):
        begin, end = _day(r["date"]), _day(r.get("end_date") or r["date"])
        found = [
            a
            for i in range((end - begin).days + 1)
            for a in by_day.get(begin + timedelta(days=i), [])
            if a["group_id"] not in taken and _fits(a, r)
        ]
        if not found:
            continue
        best = max(found, key=lambda a: _score(a, r, begin == end))
        taken.add(best["group_id"])
        out[str(r["id"])] = best
    return out


def _measures(engine: Engine, activities: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per activity (group id): its measured load, minutes, RPE and Feel."""
    from vibesynergy.query import activity_effort, training

    if not activities:
        return {}
    days = [a["local_date"] for a in activities]
    ids = [a["group_id"] for a in activities]
    loads = training.own_loads(engine, Window(min(days), max(days)), ids)
    effort = activity_effort.for_groups(engine, None, activities)
    out: dict[str, dict[str, Any]] = {}
    for a in activities:
        load = loads.get(a["group_id"])
        e = effort.get(a["group_id"]) or {}
        out[a["group_id"]] = {
            "id": a["group_id"],
            "name": a["name"],
            "sport": a["sport"],
            "minutes": a["minutes"],
            "load": round(load) if load else None,
            "rpe": (e.get("rpe") or {}).get("value"),
            "rpe_source": (e.get("rpe") or {}).get("source"),
            "feel": (e.get("feel") or {}).get("value"),
        }
    return out


def _per_hour(m: dict[str, Any]) -> float | None:
    return m["load"] * 60 / m["minutes"] if m.get("load") and m.get("minutes") else None


def measured_level(kinds: dict[str, Any], m: dict[str, Any]) -> str | None:
    """The level of one measured activity: by its load per hour, else by its RPE."""
    return event_kinds.level_of(kinds, per_hour=_per_hour(m), rpe=m.get("rpe"))


def _learned(
    kinds: dict[str, Any], learn: dict[str, Any], done: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The estimate from the last ``window`` done dates (newest first in ``done``), by the
    mean load per hour of those that have a load, else by the mean RPE."""
    window = learn["window"]
    if window is None:
        return None
    used = [m for m in done if _per_hour(m) is not None or m.get("rpe")][:window]
    if not used:
        return None
    hours = [h for m in used if (h := _per_hour(m)) is not None]
    rpes = [m["rpe"] for m in used if m.get("rpe")]
    level = (
        event_kinds.level_of(kinds, per_hour=sum(hours) / len(hours))
        if hours
        else event_kinds.level_of(kinds, rpe=sum(rpes) / len(rpes))
    )
    if level is None:
        return None
    loads = [m["load"] for m in used if m.get("load")]
    return {
        "level": level,
        "based_on": len(used),
        "mean_load": round(sum(loads) / len(loads)) if loads else None,
        "mean_rpe": round(sum(rpes) / len(rpes), 1) if rpes else None,
    }


def annotate(
    engine: Engine,
    found: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    effects: dict[str, dict[str, Any]],
    kinds: dict[str, Any],
    today: date,
) -> None:
    """Add the estimate in use and the outcome to each event's ``effect`` (in place).

    ``found``: every stored row (series and single rows), ``rows``: the occurrences as read
    (``race_series.expand``), ``effects`` per row id."""
    learn = event_kinds.learning(kinds)
    wanted = [r for r in rows if str(r["id"]) in effects]
    # The dates of a series that have been, to learn from, newest first.
    learning: dict[str, list[dict[str, Any]]] = {}
    for r in wanted:
        sid = str(r.get("series_id") or "")
        if not sid or sid in learning or r["kind"] not in learn["kinds"]:
            continue
        mine = [x for x in found if str(x["id"]) == sid or str(x.get("series_id")) == sid]
        series = next((x for x in mine if str(x["id"]) == sid), None)
        if series is None:
            continue
        gone = race_series.expand(mine, None, today, today)
        learning[sid] = sorted(
            (x for x in gone if _day(x["date"]) <= today),
            key=lambda x: _day(x["date"]),
            reverse=True,
        )[: (learn["window"] or 1) * LOOKBACK_FACTOR]
    shown = [
        r
        for r in wanted
        if _day(r["date"]) <= today and (effects[str(r["id"])].get("load") or r.get("load"))
    ]
    everything = {str(r["id"]): r for r in (*shown, *(x for g in learning.values() for x in g))}
    linked = link(engine, list(everything.values()))
    measures = _measures(engine, list({a["group_id"]: a for a in linked.values()}.values()))
    learned: dict[str, dict[str, Any] | None] = {}
    for sid, dates in learning.items():
        done = [measures[linked[str(x["id"])]["group_id"]] for x in dates if str(x["id"]) in linked]
        learned[sid] = _learned(kinds, learn, done)
    for r in wanted:
        effect = effects[str(r["id"])]
        sid = str(r.get("series_id") or "")
        own = r.get("load") if r.get("load") in LOADS and r["kind"] in LOAD_KINDS else None
        if own is not None and effect.get("load") is None:
            effect["counts_as_load"] = True
        estimate, source = effect.get("load"), "kind"
        if own is not None:
            estimate, source = own, "override"
        found_learning = learned.get(sid)
        if found_learning:
            estimate, source = found_learning["level"], "series"
            effect["learned_from"] = found_learning["based_on"]
        elif sid and learn["kinds"] and r["kind"] in learn["kinds"] and learn["missing"]:
            effect["learning_missing"] = learn["missing"]
        effect["load"] = estimate
        if estimate is not None:
            effect["load_source"] = source
            effect["counts_as_load"] = True
        if estimate is None:
            continue
        outcome: dict[str, Any] = {"state": "estimate", "level": estimate}
        a = linked.get(str(r["id"])) if str(r["id"]) in everything else None
        if a is not None:
            m = measures[a["group_id"]]
            outcome = {
                "state": "measured",
                "level": measured_level(kinds, m),
                "activity": m,
            }
        elif _day(r.get("end_date") or r["date"]) < today:
            outcome["state"] = "not_recorded"
        effect["outcome"] = outcome
