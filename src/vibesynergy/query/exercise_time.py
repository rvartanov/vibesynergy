"""How long an exercise session takes (#1111), worked out from its ``[garmin]`` block.

``seconds`` adds up what the block asks: sets, repetitions, both sides, rests and
change-overs. It is an estimate that needs no source. ``learned`` corrects it: once the same
exercises were done completely at least twice, the median of the time they really took
counts. Only the time follows; the sets, exercises and repetitions never change here.

A session is complete when the recorded sets hold every set of the block. A source that
records no sets says nothing about that: the estimate stands.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta
from statistics import median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine

from vibesynergy.query import garmin_strength
from vibesynergy.query.garmin_strength import CORE, MOBILITY, Block

log = logging.getLogger(__name__)

# (seconds per repetition, seconds to change to another exercise) per kind of block. Loaded
# repetitions are slower, and a strength exercise has a station to walk to and set up; core
# and mobility flow on the floor. How long things take, not how they should be done.
PACE = {CORE: (2.5, 0), MOBILITY: (4, 10)}
STRENGTH_PACE = (4, 60)

OVER_S = 150  # a set more may make a session this much longer than asked, not more
TIMES = 2  # as often completely done before the real time counts
KEEP = 5  # the newest of those
LOOK_BACK = timedelta(days=180)
PLAUSIBLE = (0.5, 2.0)  # of the estimate: outside it the watch ran on, or stopped early

Signature = tuple[Any, ...]


def seconds(block: Block | None) -> int | None:
    """The time a block takes; None for a class or without a block."""
    if block is None or any(s.kind == "class" for s in block.steps):
        return None
    per_rep, change = PACE.get(block.sport, STRENGTH_PACE)
    total = 0.0
    station: tuple[Any, ...] | None = None
    for step in block.steps:
        if step.kind in ("warmup", "cooldown"):
            total += step.seconds or 0
            here: tuple[Any, ...] = (step.kind,)
        else:
            one = step.seconds or (step.reps or 0) * per_rep
            total += step.sets * (one * max(1, len(step.sides)) + step.rest)
            here = (step.category, step.name) if step.category else (step.label,)
        if station is not None and here != station:
            total += change
        station = here
    return round(total - block.steps[-1].rest)  # nothing follows the last rest


def block_of(text: str | None) -> Block | None:
    """The block in a text, with or without its marker; None when it has none that reads."""
    if not text:
        return None
    if garmin_strength.MARKER not in text.lower():
        text = f"{garmin_strength.MARKER}\n{text}"
    try:
        return garmin_strength.parse_block(text)
    except garmin_strength.BlockError:
        return None


def minutes(text: str | None) -> int | None:
    """``seconds`` of the block in ``text`` in whole minutes, as a session states them."""
    found = seconds(block_of(text))
    return None if found is None else max(1, round(found / 60))


def most_sets(text: str | None) -> int:
    block = block_of(text)
    return max((s.sets for s in block.steps), default=0) if block else 0


def signature(block: Block) -> Signature:
    """What makes two sessions the same training: the same work, whatever its order, wording
    or weight."""
    steps = []
    for s in block.steps:
        amount = (s.sets, s.reps or 0, s.seconds or 0, s.rest, len(s.sides))
        steps.append((s.kind, s.category or "", s.name or "", amount))
    return (block.sport, *sorted(steps))


def complete(block: Block, extra: dict[str, Any] | None) -> bool:
    """Whether the recorded sets of an activity hold every set of the block."""
    from vibesynergy.query.strength_load import SUMMARY

    done: Counter[tuple[str, str]] = Counter()
    for item in (extra or {}).get(SUMMARY) or []:
        if isinstance(item, dict) and isinstance(item.get("sets"), int):
            category = str(item.get("category") or "")
            done[category, str(item.get("subCategory") or category)] += item["sets"]
    asked: Counter[tuple[str, str]] = Counter()
    for step in block.steps:
        if step.kind in ("exercise", garmin_strength.TIMED):
            # A timed step without an exercise code counts in the total only.
            key = (step.category or "", step.name or step.category or "")
            asked[key] += step.sets * max(1, len(step.sides))
    if not asked or sum(done.values()) < sum(asked.values()):
        return False
    return all(done[key] >= n for key, n in asked.items() if key[0])


def _done(conn: Connection, *where: Any) -> list[Any]:
    from vibesynergy.query.strength_load import SUMMARY
    from vibesynergy.store.schema import activity

    return list(
        conn.execute(
            select(
                activity.c.source_id,
                activity.c.local_date,
                activity.c.moving_s,
                activity.c.elapsed_s,
                func.json_extract(activity.c.extra, f"$.{SUMMARY}").label("sets"),
            ).where(
                activity.c.source == "garmin",
                func.json_extract(activity.c.extra, f"$.{SUMMARY}").is_not(None),
                *where,
            )
        )
    )


def _extra(row: Any) -> dict[str, Any]:
    import json

    from vibesynergy.query.strength_load import SUMMARY

    return {SUMMARY: json.loads(row.sets) if isinstance(row.sets, str) else row.sets}


def all_sets_done(engine: Engine, text: str | None, refs: Iterable[Any]) -> bool:
    """Whether one of these activities (``garmin:<id>``) holds every set of the block."""
    from vibesynergy.store.schema import activity

    block = block_of(text) if garmin_strength.MARKER in (text or "").lower() else None
    ids = [str(r).partition(":")[2] for r in refs if str(r).startswith("garmin:")]
    if block is None or not ids:
        return False
    with engine.connect() as conn:
        return any(complete(block, _extra(r)) for r in _done(conn, activity.c.source_id.in_(ids)))


def learned(engine: Engine, today: date) -> dict[Signature, int]:
    """The real time per training that was done completely at least ``TIMES`` times."""
    from vibesynergy.store.schema import activity, plan_session

    since = today - LOOK_BACK
    with engine.connect() as conn:
        by_day: dict[date, list[Any]] = {}
        for row in _done(conn, activity.c.local_date.between(since, today)):
            by_day.setdefault(row.local_date, []).append(row)
        if not by_day:
            return {}
        planned = conn.execute(
            select(plan_session.c.date, plan_session.c.workout)
            .where(plan_session.c.date.in_(sorted(by_day)), plan_session.c.status == "planned")
            .order_by(plan_session.c.date.desc(), plan_session.c.id)
        ).all()
    took: dict[Signature, list[float]] = {}
    used: set[str] = set()
    for day, workout in planned:
        block = block_of((workout or {}).get("garmin_block"))
        guess = seconds(block)
        if block is None or not guess:
            continue
        low, high = (share * guess for share in PLAUSIBLE)
        fits = [
            (abs(real - guess), r.source_id, real)
            for r in by_day[day]
            if r.source_id not in used
            and low <= (real := float(r.moving_s or r.elapsed_s or 0)) <= high
            and complete(block, _extra(r))
        ]
        if fits:
            _, ident, real = min(fits)
            used.add(ident)
            took.setdefault(signature(block), []).append(real)
    return {k: round(median(v[:KEEP])) for k, v in took.items() if len(v) >= TIMES}


def _open_step(steps: list[dict[str, Any]]) -> bool:
    """The one free step that only carries the session's length."""
    return len(steps) == 1 and bool(steps[0].get("duration_s")) and steps[0].get("kind") != "repeat"


def as_estimated(workout: dict[str, Any]) -> dict[str, Any]:
    """A stored workout with the length its exercises give, without what was learned: how
    its template writes it, so a corrected length never looks like an edit."""
    steps = workout.get("steps") or []
    found = minutes(workout.get("garmin_block")) if _open_step(steps) else None
    if found is None:
        return workout
    return {**workout, "steps": [{**steps[0], "duration_s": found * 60}]}


def fit(
    row: dict[str, Any], known: dict[Signature, int], *, name_slack_s: int = 60
) -> dict[str, Any]:
    """The ``name``, ``duration_s`` and ``workout`` a session gets from its exercises: the
    learned time, else the estimate. Empty when it has no exercises, holds steps of its own,
    or is a fixed moment (that lasts as long as the athlete set aside for it)."""
    from vibesynergy.query import plan_lint

    workout = row.get("workout") or {}
    steps = workout.get("steps") or []
    block = block_of(workout.get("garmin_block"))
    found = seconds(block)
    if block is None or not found or (steps and not _open_step(steps)):
        return {}
    if (workout.get("template") or {}).get("id") == "fixed":
        return {}
    whole = max(1, round(known.get(signature(block), found) / 60))
    name = row.get("name") or ""
    said = plan_lint.name_minutes(name)
    if said is not None and abs(said * 60 - whole * 60) > name_slack_s:
        name = plan_lint.restated(name, whole)
    if steps:
        workout = {**workout, "steps": [{**steps[0], "duration_s": whole * 60}]}
    return {"name": name, "duration_s": whole * 60, "workout": workout}
