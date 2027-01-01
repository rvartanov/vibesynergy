"""The answers the plan wizard starts with: per question a value and where it comes from
(docs/design/plan-templates.md, "The wizard's answers").

``from`` says how sure a value is, and ``basis`` what it rests on, with the facts to say so:

- ``known``: read from recorded training, a stored threshold or a setting;
- ``estimated``: worked out from something else, never measured;
- ``answered``: the athlete's own answer that still counts (``template_season.said``), with
  its day; ``recorded`` stands next to it when that differs a lot. None as its value is "I
  don't know";
- ``unknown``: nothing to go on, so no value.

The longest session and the usual week are those of the plan calculation itself
(``plan_templates.start_of``). Codes and numbers only: the page makes the sentences. Nothing
is written, and no brand's data is needed.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from sqlalchemy import Engine, select

from vibesynergy.query import plan_templates as pt
from vibesynergy.query import template_season as ts
from vibesynergy.query import threshold_tests

KNOWN = "known"
ESTIMATED = "estimated"
ANSWERED = "answered"
UNKNOWN = "unknown"
# How a stored threshold was set when nobody measured it (``athlete_threshold.METHODS``).
NOT_MEASURED = ("estimate", "device_auto")
WEEKS = 4  # the usual week is of so many whole ones (``plan_templates.start_of``)
# How often somebody trains faster, as the wizard asks it.
NEVER = "never"
SOMETIMES = "sometimes"
WEEKLY = "weekly"


class _Session(NamedTuple):
    day: date
    minutes: float
    stream: str | None


class _Period(NamedTuple):
    """What was recorded from ``first`` to ``last``. ``any``: a training of any sport was, so
    a sport without one was not done; without any, nothing is known."""

    first: date
    last: date
    any: bool
    sessions: list[_Session]

    def facts(self) -> dict[str, Any]:
        return {
            "start": self.first.isoformat(),
            "end": self.last.isoformat(),
            "sessions": len(self.sessions),
        }


def answers(engine: Engine, data_dir: Any, today: date, sport: str | None = None) -> dict[str, Any]:
    """Every question of the wizard for a goal in ``sport`` (None: the builder's own)."""
    from vibesynergy.query import plan_builder, plan_preferences

    if sport is None:
        sport = plan_builder.settings(engine, data_dir, today)["settings"].get("sport")
    elif sport not in plan_builder.SPORTS:
        raise ValueError(f"sport: one of {', '.join(plan_builder.SPORTS)}")
    chosen = plan_builder.chosen_settings(data_dir)
    sports = plan_preferences.plan_sports(sport)
    wished = plan_preferences.stored({**chosen, "sport": sport})
    kb = pt.load(engine)
    return {
        "sport": sport,
        "day": today.isoformat(),
        "sports": {
            s: {
                **_lengths(engine, data_dir, kb, chosen, today, s, alone=sports == (s,)),
                "thresholds": _thresholds(engine, today, s),
                "result": _result(engine, s),
                # The wished days of the long session, Monday 0; a swim has none.
                **({"long_days": _setting(wished, f"long_{s}_days")} if s != "swim" else {}),
            }
            for s in sports
        },
        "training_days": _setting(chosen, "training_days"),
        "hours_max": _setting(chosen, "hours_max"),
        "strength": _setting(chosen, "strength"),
        "limits": _limits(engine, today),
    }


def _unknown() -> dict[str, Any]:
    return {"value": None, "from": UNKNOWN}


def _setting(chosen: dict[str, Any], key: str) -> dict[str, Any]:
    """What the athlete chose; a default of the builder is no answer."""
    value = chosen.get(key)
    if value is None or value == []:
        return _unknown()
    return {"value": value, "from": KNOWN, "basis": "setting"}


def _limits(engine: Engine, today: date) -> dict[str, Any]:
    """The open limits in the athlete's words, with how each is read."""
    from vibesynergy.query import limits

    rows = limits.active_rows(engine)
    if not rows:
        return _unknown()
    now = {r["id"] for r in limits.on_day(rows, today)}
    value = [
        {
            "id": r["id"],
            "text": r["text"],
            "reading": r["reading"],
            "since": r["started_on"].isoformat(),
            "in_force": r["id"] in now,
        }
        for r in rows
    ]
    return {"value": value, "from": KNOWN, "basis": "limits"}


# --- how much ---------------------------------------------------------------------------------


def _lengths(
    engine: Engine,
    data_dir: Any,
    kb: dict[str, Any],
    chosen: dict[str, Any],
    today: date,
    sport: str,
    *,
    alone: bool,
) -> dict[str, dict[str, Any]]:
    """``longest``, ``week`` and ``quality`` of a sport, in minutes."""
    monday = today - timedelta(days=today.weekday())
    month = _period(engine, today - timedelta(days=pt.RECENT_DAYS), today, sport)
    weeks = _period(engine, monday - timedelta(weeks=WEEKS), monday - timedelta(days=1), sport)
    start = pt.start_of(engine, today, sport)
    rules = _rules(kb, sport, alone=alone)
    found = {
        "longest": _longest(month, start.longest),
        "week": _week(weeks, start.week),
        "quality": _quality(engine, data_dir, kb, month, sport),
        ts.SESSIONS: _sessions(weeks),
    }
    steps = {
        "longest": (rules["long_growth"], rules["long_step_minutes"]),
        "week": (rules["week_growth"], rules["week_step_minutes"]),
        "quality": (0.0, rules["hard_step_minutes"]),
    }
    for key, day in ts.answered(chosen, sport, today).items():
        value = chosen[ts.START][sport][key]
        recorded, known = found[key], found[key]["value"]
        found[key] = {"value": value, "from": ANSWERED, "day": day}
        if known is not None and key in steps and _apart(value, known, *steps[key]):
            found[key]["recorded"] = recorded
    levels = faster_levels(kb, sport)
    minutes = found["quality"]["value"]
    if found["quality"]["from"] == ANSWERED and minutes is not None:
        found["quality"]["often"] = max((n, k) for k, n in levels.items() if n <= minutes)[1]
    # What the page needs to compare an answer that is changed with what was recorded.
    return {**found, "faster": levels, "steps": {k: list(v) for k, v in steps.items()}}


def _sessions(weeks: _Period) -> dict[str, Any]:
    """How many sessions a usual week had."""
    if not weeks.any:
        return _unknown()
    value = math.floor(len(weeks.sessions) / WEEKS + 0.5)
    return {"value": value, "from": KNOWN, "basis": "recorded", **weeks.facts(), "weeks": WEEKS}


def _rules(kb: dict[str, Any], sport: str, *, alone: bool) -> dict[str, Any]:
    """As the season has them: a triathlon and a sport of its own size have their own steps."""
    own = {} if alone and sport == "run" else kb["rules"]["by_sport"][sport]
    return {**kb["rules"], **own}


def faster_levels(kb: dict[str, Any], sport: str) -> dict[str, float]:
    """What "never", "now and then" and "every week" mean in minutes at threshold in one
    session, by the knowledge base. Now and then: what makes a session a hard one. Every week:
    the hard work a week may begin with."""
    rules = _rules(kb, sport, alone=False)
    sometimes = float(rules["hard_threshold_minutes"])
    weekly = max(sometimes, float(rules["hard_first_minutes"]))
    return {NEVER: 0.0, SOMETIMES: sometimes, WEEKLY: weekly}


def _apart(value: float | None, known: float, growth: float, step: float) -> bool:
    """Whether an answer differs a lot from what was recorded: by more than the knowledge base
    lets that length grow in one step. "I don't know" differs from anything that was done."""
    low, high = sorted((value or 0.0, known))
    return high > pt.safe(low, growth, step) if value is not None else known > 0


def _period(engine: Engine, first: date, last: date, sport: str) -> _Period:
    """The trainings that count for the plan calculation (``recent_start``)."""
    from vibesynergy.query import own_load, training
    from vibesynergy.query.plan import family
    from vibesynergy.store.schema import activity_unified as t

    second = training.second_records(engine, first, last)
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.local_date, t.c.sport, t.c.moving_s, t.c.elapsed_s, t.c.stream_key)
            .where(t.c.local_date.between(first, last), t.c.group_id.not_in(second))
            .order_by(t.c.local_date, t.c.group_id)
        ).all()
    mine = [
        _Session(r.local_date, float(r.moving_s or r.elapsed_s or 0) / 60, r.stream_key)
        for r in rows
        if str(r.sport or "").lower() not in own_load.PARENT_SPORTS and family(r.sport) == sport
    ]
    return _Period(first, last, bool(rows), mine)


def _longest(month: _Period, minutes: float | None) -> dict[str, Any]:
    if not month.any or minutes is None:
        return _unknown()
    out = {"value": round(minutes, 1), "from": KNOWN, "basis": "recorded", **month.facts()}
    if month.sessions:
        out["on"] = max(month.sessions, key=lambda s: s.minutes).day.isoformat()
    return out


def _week(weeks: _Period, minutes: float | None) -> dict[str, Any]:
    if not weeks.any or minutes is None:
        return _unknown()
    active = {(s.day - weeks.first).days // 7 for s in weeks.sessions}
    return {
        "value": round(minutes, 1),
        "from": KNOWN,
        "basis": "recorded",
        **weeks.facts(),
        "weeks": WEEKS,
        "weeks_active": len(active),
    }


# --- hard work --------------------------------------------------------------------------------


def _quality(
    engine: Engine,
    data_dir: Any,
    kb: dict[str, Any],
    month: _Period,
    sport: str,
) -> dict[str, Any]:
    """The most minutes at or above threshold in one session of the last month, estimated from
    the recordings (heart rate, power on the bike, speed on foot) and the threshold of that
    day. Fewer minutes than make a session a hard one in the knowledge base are a hill or a
    gust: none, with what was seen as ``seen``. ``read``: the sessions with such a recording.
    That there was no hard work is only said when nothing that long is left unread. ``often``:
    every week only when each of the last four weeks had such a session."""
    from vibesynergy.query import training

    if not month.any:
        return _unknown()
    facts = {"from": ESTIMATED, "basis": "recordings", **month.facts()}
    if not month.sessions:  # nothing done holds no hard work, and that is no estimate
        return {"value": 0.0, **facts, "from": KNOWN, "basis": "recorded", "often": NEVER}
    timeline = training.threshold_timeline(engine)
    parquet = Path(data_dir) / "parquet"
    best: _Session | None = None
    least = kb["rules"]["hard_threshold_minutes"]
    most, read, unread = 0.0, 0, 0.0
    hard: set[int] = set()  # the weeks back from the last day with a hard session
    for s in month.sessions:
        bounds = []
        for measure, (column, metric) in ts.RECORDED.get(sport, {}).items():
            if threshold := timeline.value(sport, metric, s.day):
                whole = 1000 / threshold if measure == "pace" else threshold
                # "At" counts too, and the reader counts what lies above a bound.
                bounds.append((column, math.nextafter(_at(kb, sport, measure) * whole, 0)))
        found = ts._above(parquet, s.stream, tuple(bounds)) if bounds and s.stream else None  # pyright: ignore[reportPrivateUsage]
        if found is None:
            unread = max(unread, s.minutes)
            continue
        above, recorded = found
        minutes = min(max(above.values()), s.minutes)
        # Speed alone says what was hard, not what was easy: a hill makes it low.
        unread = max(unread, s.minutes - (recorded or 0.0))
        read += recorded is not None or minutes >= least
        if minutes >= least:
            hard.add((month.last - s.day).days // 7)
        if minutes > most:
            best, most = s, minutes
    if best and most >= least:
        often = WEEKLY if hard >= set(range(WEEKS)) else SOMETIMES
        on = best.day.isoformat()
        return {"value": round(most, 1), **facts, "read": read, "on": on, "often": often}
    if unread >= least:
        return _unknown()
    return {"value": 0.0, **facts, "read": read, "seen": round(most, 1), "often": NEVER}


def _at(kb: dict[str, Any], sport: str, measure: str) -> float:
    """From this share of the threshold on a minute is one at threshold: the least the efforts
    that count as such ask in the knowledge base, or the threshold itself without any."""
    lows = [
        found[measure][0]
        for name, found in kb["measures"][sport].items()
        if kb["efforts"].get(name, {}).get("counts") == "threshold" and measure in found
    ]
    return min(lows, default=100) / 100


# --- thresholds -------------------------------------------------------------------------------


def _result(engine: Engine, sport: str) -> dict[str, Any] | None:
    """The result a threshold of ``sport`` can be worked out from: for a run any distance, else
    the test of the knowledge base (minutes on the bike, two distances in the water). None when
    there is none."""
    if sport == "run":
        return {}
    return test_of(threshold_tests.protocol(engine), sport)


def test_of(proto: dict[str, Any], sport: str) -> dict[str, Any] | None:
    """What the threshold test of a ride or a swim asks, when the knowledge base says it."""
    if sport == "ride":
        return {"minutes": proto["ftp_minutes"]} if proto["ftp_minutes"] else None
    long_m, short_m = proto["css_long_m"], proto["css_short_m"]
    return {"long_m": long_m, "short_m": short_m} if long_m and short_m else None


def _thresholds(engine: Engine, today: date, sport: str) -> dict[str, dict[str, Any]]:
    """The thresholds a template can go by in ``sport``, by name."""
    from vibesynergy.query import race_predictions, thresholds

    stored = thresholds.current_values(engine).get(ts.THRESHOLD_SPORT[sport]) or {}
    units = dict(thresholds.SPORT_METRICS[ts.THRESHOLD_SPORT[sport]])
    out = {}
    for (of, _measure), metric in pt.THRESHOLD.items():
        if of != sport:
            continue
        out[metric] = {**_unknown(), "unit": units[metric]}
        if row := stored.get(metric):
            out[metric] |= {
                "value": float(row["value"]),
                "from": ESTIMATED if row["method"] in NOT_MEASURED else KNOWN,
                "basis": "threshold",
                "method": row["method"],
                "on": row["date_set"],
                "activity": row["activity_id"],
            }
    unset = sport == "run" and out["threshold_pace"]["from"] == UNKNOWN
    if unset and (race := race_predictions.threshold_from_race(engine, today)):
        out["threshold_pace"] |= {
            "value": round(race["pace_s_per_km"], 1),
            "from": ESTIMATED,
            "basis": "race",
            "on": race["date"],
            "activity": race["activity"],
            "distance_m": race["distance_m"],
            "seconds": race["seconds"],
            "certainty": race["certainty"],
        }
    return out
