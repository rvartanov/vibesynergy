"""Build on your recent training (#251): where the athlete is when the season is built.

With the builder setting ``recent`` on (the default), a build or revision does not start
from zero. The first new week starts from the hours he actually trained over the last weeks
(done, per sport), within his hours range and rising no faster than the ramp rule; the
rhythm goes on where it is (after a recovery week load week 1, in load week 2 of a 3:1 load
week 3), the base and build weeks already done count, so a revision does not restart base,
the long sessions start from the long session he does now (``long_now``, #290), and a
recent A race, an open injury, his fitness and form, a recent test and missed weeks
count too. Agreements and hand edits stay protected by ``plan_builder.merge`` as before.

Every coaching value comes from the KB ``season-method`` article, table ``[recent]``
(``REQUIRED``). Without it the build names the missing rule (``kb_rule_missing``) and builds
as with the setting off: never from values in code. Nothing is written here.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.core.user_datetime import format_user_date

TABLE = "recent"
# The keys of ``[recent]`` and what each must be. "share": a number from 0 to 1; "ramp": a
# number of 0 or more; "weeks": a whole number of weeks; "flag": true or false; "pct": any
# number (form % of fitness is negative when tired).
REQUIRED: dict[str, str] = {
    "lookback_weeks": "weeks",
    "max_ramp": "ramp",
    "missed_share": "share",
    "missed_in_average": "flag",
    "missed_is_recovery": "flag",
    "injury_max_ramp": "ramp",
    "hold_below_form_pct": "pct",
    "test_fresh_weeks": "weeks",
}
# The plan's sports whose done hours count toward the week's hours (strength with it on).
COUNTED = ("run", "ride", "swim", "strength")
# The thresholds' sport names (``thresholds.canonical``) as the plan's, and the thresholds
# its test (``plan_builder.TESTS``) sets.
_THRESHOLD_SPORT = {"run": "run", "bike": "ride", "swim": "swim"}
_TESTED = {"run": ("threshold_pace", "lthr"), "bike": ("ftp",), "swim": ("css",)}
SPORT_TEXT = {"run": "loop", "ride": "fiets", "swim": "zwem", "strength": "kracht"}


def rule(kb: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    """The ``[recent]`` values, or None and the rules that are missing (``recent`` when the
    whole table is, else ``recent.<key>`` per key that is missing or not valid)."""
    table = kb.get(TABLE)
    if not isinstance(table, dict):
        return None, [TABLE]
    out: dict[str, Any] = {}
    missing: list[str] = []
    for key, kind in REQUIRED.items():
        value = table.get(key)
        if kind == "flag":
            ok = isinstance(value, bool)
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            ok = False
        elif kind == "weeks":
            ok = isinstance(value, int) and (value >= 1 if key == "lookback_weeks" else value >= 0)
        elif kind == "share":
            ok = 0 <= value <= 1
        elif kind == "ramp":
            ok = value >= 0
        else:
            ok = True
        if ok:
            out[key] = value
        else:
            missing.append(f"{TABLE}.{key}")
    return (None, missing) if missing else (out, [])


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _floor_quarter(hours: float) -> float:
    return math.floor(hours * 4 + 1e-9) / 4


def _done(
    engine: Engine, first: date, last: date, sports: set[str]
) -> dict[date, dict[str, float]]:
    """Hours done per week (Monday) and sport from ``first`` to ``last``; a multisport
    container does not count (its parts do)."""
    from vibesynergy.query import own_load
    from vibesynergy.query import plan as plan_q
    from vibesynergy.store.schema import activity_unified as t

    out: dict[date, dict[str, float]] = {}
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.local_date, t.c.sport, t.c.moving_s, t.c.elapsed_s).where(
                t.c.local_date.between(first, last)
            )
        ).all()
    for day, sport, moving, elapsed in rows:
        if str(sport or "").lower() in own_load.PARENT_SPORTS:
            continue
        family = plan_q.family(sport)
        if family not in sports:
            continue
        week = out.setdefault(_monday(day), {})
        week[family] = week.get(family, 0.0) + float(moving or elapsed or 0) / 3600
    return out


def _longest(
    engine: Engine, first: date, last: date, sports: set[str]
) -> dict[date, dict[str, float]]:
    """Minutes of the longest single session per week (Monday) and sport from ``first`` to
    ``last``; a multisport container does not count (its parts do)."""
    from vibesynergy.query import own_load
    from vibesynergy.query import plan as plan_q
    from vibesynergy.store.schema import activity_unified as t

    out: dict[date, dict[str, float]] = {}
    with engine.connect() as conn:
        rows = conn.execute(
            select(t.c.local_date, t.c.sport, t.c.moving_s, t.c.elapsed_s).where(
                t.c.local_date.between(first, last)
            )
        ).all()
    for day, sport, moving, elapsed in rows:
        if str(sport or "").lower() in own_load.PARENT_SPORTS:
            continue
        family = plan_q.family(sport)
        if family not in sports:
            continue
        week = out.setdefault(_monday(day), {})
        week[family] = max(week.get(family, 0.0), float(moving or elapsed or 0) / 60)
    return out


def long_now(by_week: dict[date, dict[str, float]]) -> dict[str, int]:
    """Per sport the long session the athlete does now (#290 F20): of every week that has
    a session of the sport its longest one, and of those weeks the middle value (so one
    race or one short week does not set it), in whole minutes rounded to five."""
    out: dict[str, int] = {}
    for sport in sorted({s for week in by_week.values() for s in week}):
        found = [week[sport] for week in by_week.values() if week.get(sport, 0) > 0]
        if found:
            out[sport] = int(round(median(found) / 5) * 5)
    return {sport: minutes for sport, minutes in out.items() if minutes > 0}


def _plan_weeks(engine: Engine) -> tuple[dict[date, dict[str, Any]], date | None]:
    """The current plan's weeks by Monday (n, phase, kind, planned hours) and its start."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan, plan_target, plan_week

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return {}, None
    with engine.connect() as conn:
        start = conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
        rows = conn.execute(select(plan_week).where(plan_week.c.plan_id == plan_id)).mappings()
        weeks = {r["monday"]: dict(r) for r in rows}
        targets: dict[int, float] = {}
        for week, seconds in conn.execute(
            select(plan_target.c.week, plan_target.c.time_s).where(plan_target.c.plan_id == plan_id)
        ):
            targets[week] = targets.get(week, 0.0) + float(seconds or 0)
    for row in weeks.values():
        found = row.get("hours")
        hours: dict[str, Any] = found if isinstance(found, dict) else {}
        planned = sum(float(v) for v in hours.values() if isinstance(v, (int, float)))
        row["planned"] = planned or targets.get(row["n"], 0.0) / 3600 or None
    return weeks, start


def week_number(weeks: dict[date, dict[str, Any]], start: date | None, monday: date) -> int | None:
    """The plan's number of the week of ``monday`` (as ``plan_revision`` counts), or None
    without a plan."""
    if monday in weeks:
        return weeks[monday]["n"]
    if weeks:
        anchor, row = next(iter(weeks.items()))
        n = row["n"] + (monday - anchor).days // 7
    elif start is not None:
        n = 1 + (monday - _monday(start)).days // 7
    else:
        return None
    return n if n >= 1 else None


def _fitness(engine: Engine, today: date) -> dict[str, Any]:
    """Fitness (CTL), fatigue (ATL) and form % today, from the load VibeSynergy keeps; empty
    when it cannot be worked out."""
    from vibesynergy.core.timeutil import Window
    from vibesynergy.query import training

    try:
        found = training.training_load(engine, Window(today - timedelta(days=6), today))
    except Exception:
        return {}
    current = found.get("current") or {}
    return {k: current.get(k) for k in ("ctl", "atl", "form_pct")}


def _open_injuries(engine: Engine) -> int:
    from vibesynergy.store.schema import injury

    with engine.connect() as conn:
        return len(conn.execute(select(injury.c.id).where(injury.c.status != "resolved")).all())


def last_tests(engine: Engine) -> dict[str, date]:
    """Per plan sport the day of its newest current threshold: the athlete's last real test
    (#290 F21: the builder plans the next one at least the KB's spacing later)."""
    from vibesynergy.query import thresholds

    out: dict[str, date] = {}
    for sport, metrics in thresholds.current_values(engine).items():
        mine = _THRESHOLD_SPORT.get(sport)
        if mine is None:
            continue
        days = [
            date.fromisoformat(str(row["date_set"])[:10])
            for metric, row in metrics.items()
            if metric in _TESTED.get(sport, ()) and row.get("date_set")
        ]
        if days:
            out[mine] = max(out.get(mine, max(days)), max(days))
    return out


def _fresh_tests(engine: Engine, weeks: int) -> dict[str, date]:
    """Per plan sport, until when a test is not planned again: ``weeks`` after its newest
    current threshold."""
    if weeks <= 0:
        return {}
    return {sport: day + timedelta(days=7 * weeks) for sport, day in last_tests(engine).items()}


def _last_races(engine: Engine, today: date, since: date, until: date) -> list[dict[str, Any]]:
    """The races from ``since`` to ``until`` (the day before the first new week), oldest
    first: a race between today and that Monday is behind the first new week too (#793)."""
    from vibesynergy.query import races

    return races.rows(engine, today, since=since, until=until)


def start_point(
    engine: Engine,
    current: dict[str, Any],
    kb: dict[str, Any],
    today: date,
    start: date,
    sports: list[str],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[dict[str, Any]]]:
    """(begin, info, notes): ``begin`` is what the season engine starts from (None: build
    from the settings alone, as with ``recent`` off); ``info`` is the starting point to
    show (None with the setting off); ``notes`` are what the revision must name.

    ``sports``: the plan's endurance sports; strength counts when it is on."""
    from vibesynergy.query import season_method

    if current.get("recent") is False:
        return None, None, []
    values, missing = rule(kb)
    if values is None:
        notes = [{"kind": "kb_rule_missing", "rule": r} for r in missing]
        info = {"on": True, "used": False, "reason": "kb_rule_missing", "missing": missing}
        return None, info, notes
    counted = set(sports) | ({"strength"} if current.get("strength") else set())
    this_monday = _monday(today)
    n = int(values["lookback_weeks"])
    lookback = [this_monday - timedelta(days=7 * k) for k in range(n, 0, -1)]
    done = _done(engine, lookback[0], this_monday - timedelta(days=1), counted)
    weeks, plan_start = _plan_weeks(engine)
    missed: set[date] = set()
    for monday in lookback:
        total = sum(done.get(monday, {}).values())
        planned = (weeks.get(monday) or {}).get("planned")
        if (planned and total < values["missed_share"] * planned) or (not planned and total <= 0):
            missed.add(monday)
    averaged = [m for m in lookback if values["missed_in_average"] or m not in missed]
    if not averaged or not any(sum(done.get(m, {}).values()) > 0 for m in averaged):
        text = (
            "Geen recente training gevonden om op verder te bouwen: het schema begint bij je "
            "gekozen uren."
        )
        info = {"on": True, "used": False, "reason": "no_history", "weeks": n, "text": text}
        return None, info, [{"kind": "recent", "reason": "no_history", "text": text}]
    per_sport = {
        s: round(sum(done.get(m, {}).get(s, 0.0) for m in averaged) / len(averaged), 2)
        for s in COUNTED
        if s in counted
    }
    average = round(sum(per_sport.values()), 2)
    notes: list[dict[str, Any]] = []
    # The long session he does now, per sport: the plan's long sessions start there (#290).
    longest = long_now(_longest(engine, lookback[0], this_monday - timedelta(days=1), set(sports)))

    # A recent A race: its recovery weeks first, then a new season (nothing to continue).
    behind = _last_races(engine, today, lookback[0], max(today, start - timedelta(days=1)))
    a_races = [r for r in behind if r.get("priority") == "A"]
    race = a_races[-1] if a_races else None
    recovery = 0
    after_race: str | None = None
    if race is not None:
        weeks_after = season_method.number(kb, "races", "A", "recovery_weeks")
        if weeks_after is None:
            notes.append({"kind": "kb_rule_missing", "rule": "races.A.recovery_weeks"})
        else:
            passed = (start - _monday(race["date"])).days // 7 - 1
            recovery = max(int(weeks_after) - passed, 0)
    if not recovery:
        # A long B or C race in the week before the first new one: that week is a recovery
        # week too (#783), the same rule the builder applies to a race inside the season.
        after_race, race_row = _after_long_race(behind, kb, start, notes)
        if after_race is not None:
            recovery, race = 1, race_row

    # The rhythm and the phase: walk back from the week before the first new one.
    position = base_done = build_done = 0
    phase: str | None = None
    rhythm_open = True
    monday = start - timedelta(days=7)
    while monday in weeks and (race is None or monday > _monday(race["date"])):
        row = weeks[monday]
        week_phase = row.get("phase")
        if week_phase not in ("base", "build"):
            break
        kind = row.get("kind")
        if monday in missed:
            kind = "recovery" if values["missed_is_recovery"] else None
        else:
            if week_phase == "base":
                base_done += 1
            else:
                build_done += 1
        if phase is None:
            phase = week_phase
        if rhythm_open and kind is not None:
            if kind == "load" and week_phase == phase:
                position += 1
            else:
                rhythm_open = False
        monday -= timedelta(days=7)
    if recovery:
        # Still recovering from the race: the next block starts fresh after it.
        position = base_done = build_done = 0
        phase = None

    # How fast the first weeks may rise.
    fitness = _fitness(engine, today)
    injuries = _open_injuries(engine)
    ramp = float(values["max_ramp"])
    first_ramp = ramp
    block_ramp = None
    if injuries:
        block_ramp = float(values["injury_max_ramp"])
        first_ramp = min(first_ramp, block_ramp)
    form = fitness.get("form_pct")
    held = form is not None and form < float(values["hold_below_form_pct"])
    if held:
        first_ramp = 0.0
    low = float(current.get("hours_min") or 0)
    high = float(current.get("hours_max") or 0)
    first = _floor_quarter(min(high, average * (1 + first_ramp))) if high else 0.0
    # A replan from a later week (#824): the load weeks that stay before it already build on
    # today, so the new ones go on from the last of them, not from today's hours again. A
    # race with recovery weeks starts anew: the weeks before it do not count.
    kept_hours = next(
        (
            float(weeks[monday]["planned"])
            for monday in sorted(weeks, reverse=True)
            if this_monday < monday < start
            and (race is None or monday > _monday(race["date"]))
            and weeks[monday].get("kind") == "load"
            and weeks[monday]["planned"]
        ),
        None,
    )
    if recovery:
        kept_hours = None
    begins = first if kept_hours is None else kept_hours
    if begins < low:
        notes.append(
            {
                "kind": "setting",
                "setting": "hours_min",
                "chosen": low,
                "used": begins,
                "text": (
                    f"Je gekozen minimum van {_hours_text(low)} u ligt boven wat je de laatste "
                    f"weken trainde: het schema begint op {_hours_text(first)} u en bouwt "
                    "vandaar op."
                    if kept_hours is None
                    else f"Je gekozen minimum van {_hours_text(low)} u ligt boven de laatste "
                    f"opbouwweek die blijft staan ({_hours_text(kept_hours)} u): het schema "
                    "bouwt vandaar op."
                ),
            }
        )
    begin = {
        "recovery_weeks": recovery,
        "kept_hours": kept_hours,
        "position": position,
        "phase": phase,
        "base_done": base_done,
        "build_done": build_done,
        "first_hours": first,
        "ramp": ramp,
        "block_ramp": block_ramp,
        "no_tests": _fresh_tests(engine, int(values["test_fresh_weeks"])),
        "longest": longest,
        "after_race": after_race,
    }
    info = {
        "on": True,
        "used": True,
        "weeks": n,
        "average": average,
        "sports": per_sport,
        "longest": longest,
        "missed": len(missed),
        "missed_counted": bool(values["missed_in_average"]),
        "fitness": fitness,
        "held": held,
        "injuries": injuries,
        "race": {"title": race["title"], "date": race["date"].isoformat()} if race else None,
        "race_recovery_weeks": recovery,
        "phase": phase,
        "base_done": base_done,
        "build_done": build_done,
        "position": position,
        "tests_later": sorted(s for s, until in begin["no_tests"].items() if until > start),
        "_weeks": weeks,
        "_plan_start": plan_start,
    }
    return begin, info, notes


def _after_long_race(
    behind: list[dict[str, Any]], kb: dict[str, Any], start: date, notes: list[dict[str, Any]]
) -> tuple[str | None, dict[str, Any] | None]:
    """(priority, race) of the last B or C race in the week before ``start`` that takes
    longer than the season method's ``[races.<P>] recovery_week_over_minutes``; else
    (None, None). A missing rule or race length is named, never filled in."""
    from vibesynergy.query import plan_builder, season_method

    monday = start - timedelta(days=7)
    for r in reversed(behind):
        priority = r.get("priority")
        if priority not in ("B", "C") or not monday <= r["date"] < start:
            continue
        over = season_method.number(kb, "races", priority, "recovery_week_over_minutes")
        if over is None:
            note = plan_builder.race_rule_note(f"races.{priority}.recovery_week_over_minutes")
            if note not in notes:
                notes.append(note)
            continue
        minutes = plan_builder.race_minutes(r, kb)
        if minutes is None:
            note = plan_builder.race_rule_note("race_length.minutes_per_km")
            if note not in notes:
                notes.append(note)
            continue
        if minutes > over:
            return str(priority), r
    return None, None


def _hours_text(hours: float) -> str:
    return f"{hours:.1f}".replace(".", ",").replace(",0", "")


def finish(info: dict[str, Any], season_weeks: list[dict[str, Any]]) -> dict[str, Any]:
    """The starting point with the season's first week and next recovery week, and its
    line in Dutch (the plan's language), e.g. "Laatste 4 weken gemiddeld 8,5 u (loop 3,1 ·
    fiets 3,4); start week 6 op 9 u, herstelweek 9 volgt je ritme"."""
    weeks = info.pop("_weeks", {})
    plan_start = info.pop("_plan_start", None)
    if not info.get("used") or not season_weeks:
        return info
    first = season_weeks[0]
    monday = date.fromisoformat(first["start"])
    info["first"] = {
        "monday": first["start"],
        "week": week_number(weeks, plan_start, monday),
        "hours": first["hours"],
        "phase": first["phase"],
        "kind": first["kind"],
    }
    recovery = next((w for w in season_weeks[1:] if w["kind"] == "recovery"), None)
    if first["kind"] == "recovery":
        recovery = first
    info["next_recovery"] = (
        {
            "monday": recovery["start"],
            "week": week_number(weeks, plan_start, date.fromisoformat(recovery["start"])),
        }
        if recovery
        else None
    )
    info["text"] = line(info)
    return info


def _week_text(item: dict[str, Any]) -> str:
    if item.get("week"):
        return f"week {item['week']}"
    day = date.fromisoformat(item["monday"])
    return f"de week van {format_user_date(day)}"


# What ``line`` is written from; the revision stores it with the line (#273).
LINE_KEYS = (
    "weeks",
    "average",
    "sports",
    "first",
    "next_recovery",
    "race_recovery_weeks",
    "injuries",
    "held",
    "missed",
    "missed_counted",
    "longest",
)


def line(info: dict[str, Any]) -> str:
    """The starting point in one Dutch line."""
    split = " · ".join(
        f"{SPORT_TEXT.get(s, s)} {_hours_text(h)}" for s, h in info["sports"].items() if h > 0
    )
    out = f"Laatste {info['weeks']} weken gemiddeld {_hours_text(info['average'])} u"
    out += f" ({split})" if split else ""
    first = info["first"]
    out += f"; start {_week_text(first)} op {_hours_text(first['hours'])} u"
    recovery = info.get("next_recovery")
    if recovery and recovery["monday"] == first["monday"]:
        out += " (een herstelweek)"
    elif recovery and recovery.get("week"):
        out += f", herstelweek {recovery['week']} volgt je ritme"
    elif recovery:
        out += f", de herstelweek in {_week_text(recovery)} volgt je ritme"
    extra = []
    if info.get("race_recovery_weeks"):
        extra.append(f"eerst {info['race_recovery_weeks']} herstelweek na je wedstrijd")
    if info.get("injuries"):
        extra.append("met een open blessure bouw je de eerste weken niet sneller op")
    if info.get("held"):
        extra.append("je bent moe, dus de eerste week bouwt niet op")
    if info.get("missed"):
        counted = "telt mee" if info.get("missed_counted") else "telt niet mee"
        extra.append(f"{info['missed']} gemiste week {counted} in het gemiddelde")
    longest = " · ".join(
        f"{SPORT_TEXT.get(s, s)} {m} min" for s, m in (info.get("longest") or {}).items()
    )
    if longest:
        extra.append(f"je langste sessie nu: {longest}")
    if extra:
        out += "; " + "; ".join(extra)
    return out + "."
