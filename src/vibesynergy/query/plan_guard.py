"""The check before a plan is stored (docs/design/plan-templates.md, "Check and store").

Every revision passes here (``plan_revision.apply`` and ``amend``), whoever made it: the
builder, a ready-made plan, a proposal, a concept or the AI coach. It looks for what a change
breaks without anyone meaning to:

- **a half group**: a part of a combined workout gone while the other parts stay as they were;
- **a week twice**: the sessions a week has stay beside those of a new plan
  (``plan_builder.two_sets``, for what the builder makes);
- **a lost stimulus**: a session whose name and template promise blocks its steps do not have.

It guards the work of the app, not the athlete: only what this change breaks counts, never
what was there before. A limit applies at once: a part of a paused sport may always go. A
smaller group on purpose is possible: then the change holds the parts that stay as well.
Whether the plan still holds what the goal asks is ``plan_goal``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from functools import cache
from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import multisport

GROUP = "group"
STIMULUS = "stimulus"
WEEK = "week"
PLANNED = "planned"
# The two sessions of a brick the builder writes in the ride's and the run's own slots.
PAIR = "brick pair"
PAIR_PARTS = {"ride_brick": 1, "run_brick": 2}
LOSES = "the combined workout on {day} would lose a part"
SMALLER = "; to make it smaller, change the parts that stay too"
TWICE = "the combined workout on {day} would have two parts in one place"


def two_sets(weeks: list[str]) -> list[dict[str, Any]]:
    """The faults of weeks (their Monday) that would hold two sets of sessions."""
    return [
        {
            "kind": WEEK,
            "date": monday,
            "sessions": [],
            "text": f"the week of {monday} would have the sessions of two plans",
        }
        for monday in weeks
    ]


class Broken(ValueError):
    """The change would leave a part of the plan broken: nothing is stored."""

    code = "plan_broken"

    def __init__(self, found: list[dict[str, Any]]) -> None:
        self.faults = found
        said = "; ".join(f["text"] for f in found[:3])
        super().__init__(f"nothing stored, the plan stays as it was: {said}")

    @property
    def week(self) -> str | None:
        """The Monday of the first week that would hold two sets of sessions: the portal says
        that in the athlete's language, with the date as they write it."""
        return next((f["date"] for f in self.faults if f["kind"] == WEEK), None)


def _leaves(steps: list[dict[str, Any]], times: int = 1) -> list[tuple[dict[str, Any], int]]:
    out: list[tuple[dict[str, Any], int]] = []
    for step in steps:
        if step.get("kind") == "repeat":
            out += _leaves(step.get("steps") or [], times * int(step.get("times") or 1))
        else:
            out.append((step, times))
    return out


def _count(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and value > 0 else 0.0


def promised(params: dict[str, Any]) -> tuple[int, str, float] | None:
    """The blocks a template's parameters name: how many, and the length of one as the step
    field and its value. None when they name none."""
    reps = int(_count(params.get("reps")))
    if reps and (minutes := _count(params.get("work_min"))):
        return reps, "duration_s", minutes * 60
    if reps and (metres := _count(params.get("metres"))):
        return reps, "distance_m", metres
    if block := _count(params.get("block_minutes")):
        return 1, "duration_s", block * 60
    return None


def _count_blocks(steps: list[dict[str, Any]], field: str, size: float) -> int:
    return sum(
        times
        for step, times in _leaves(steps)
        if step.get("kind") == "work" and abs(_count(step.get(field)) - size) < 1
    )


def lack(
    session: dict[str, Any],
    method: Callable[[], Any] | None = None,
    by_stamp: Callable[[Any, Any], Any] | None = None,
) -> tuple[float, str] | None:
    """How much of its promised blocks a stored session lacks, as a share and in words. A
    template may leave its blocks out itself (a brick ride too short for them): what it would
    write now with these parameters is the most a session can lack. ``method``: gives the
    method in use; reading it takes a while, so only a session that lacks something asks.
    ``by_stamp``: the method for a stamp (``template_season.method_for``): a plan template's
    workout is judged by the method it was made with."""
    from vibesynergy.query import equipment, template_season, workout_library

    workout = session.get("workout") or {}
    stamp = workout.get("template")
    steps = workout.get("steps") or []
    if not isinstance(stamp, dict) or not steps:
        return None
    asked = promised(stamp.get("params") or {})
    if asked is None:
        return None
    reps, field, size = asked
    if field == "distance_m" and (pool := _count(stamp.get("pool_m"))):
        # Whole lengths of the athlete's pool. A test keeps its own metres in any pool, and has
        # no pool in its stamp.
        size = equipment.whole_lengths(size, pool)
    made = _count_blocks(steps, field, size)
    if made >= reps:
        return None
    used = (by_stamp or template_season.method_for)(stamp, method() if method else None)
    own = workout_library.steps_of(str(stamp.get("id")), stamp.get("params") or {}, used)
    if own is not None and made >= _count_blocks(own, field, asked[2]):
        return None
    unit = f"{size / 60:g} min" if field == "duration_s" else f"{size:g} m"
    return 1 - made / reps, f"{made} of {reps} blocks of {unit}"


def part(row: dict[str, Any]) -> tuple[str, int] | None:
    """The combined workout a session is a part of, and its place in it: by its slot, or as
    the ride or the run of a brick the builder wrote as two sessions of one day."""
    found = multisport.slot_part(row.get("slot"))
    if found is not None:
        return found
    stamp = (row.get("workout") or {}).get("template")
    if not isinstance(stamp, dict):
        return None
    order = PAIR_PARTS.get(str(stamp.get("id")))
    return (PAIR, order) if order else None


def _time(row: dict[str, Any]) -> Any:
    return ((row.get("workout") or {}).get("template") or {}).get("time")


def place(row: dict[str, Any]) -> tuple[str, str, Any] | None:
    """The combined workout a session is a part of: its day, group and, for a ride and a run in
    their own slots, the time of day."""
    found = part(row)
    if found is None:
        return None
    return str(row["date"])[:10], found[0], _time(row) if found[0] == PAIR else None


def together(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two sessions are parts of one combined workout: the same day and group, and a
    ride and a run in their own slots also the same time of day (``brick_pairs.same_time``)."""
    from vibesynergy.query import brick_pairs

    one, two = part(a), part(b)
    if one is None or two is None or one[0] != two[0]:
        return False
    if str(a["date"])[:10] != str(b["date"])[:10]:
        return False
    return one[0] != PAIR or (one[1] != two[1] and brick_pairs.same_time(_time(a), _time(b)))


def _half_pairs(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    touched: set[str],
    may_go: Callable[[str, str], bool] | None,
) -> list[dict[str, Any]]:
    """The rides and runs of a brick in slots of their own that lose their other half while
    they stay as they are, and the ones that get a second session in the same place."""

    def halves(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [r for r in rows if (part(r) or ("",))[0] == PAIR and _planned(r)]

    def twins(rows: list[dict[str, Any]], row: dict[str, Any]) -> int:
        mine = (str(row["date"])[:10], part(row), _time(row))
        return sum((str(r["date"])[:10], part(r), _time(r)) == mine for r in rows)

    old, new = halves(before), halves(after)
    out = []
    for row in new:
        day = str(row["date"])[:10]
        had = [r for r in old if together(row, r)]
        paused = any(may_go and may_go(day, str(r.get("sport") or "")) for r in had)
        kept = str(row["id"]) not in touched
        if kept and had and not paused and not any(together(row, r) for r in new):
            text = LOSES.format(day=day) + SMALLER
        elif twins(new, row) > max(1, twins(old, row)):
            text = TWICE.format(day=day)
        else:
            continue
        out.append(
            {"kind": GROUP, "date": day, "group": PAIR, "sessions": [str(row["id"])], "text": text}
        )
    return out


Member = tuple[int, str, str]  # its place, session id and sport


def _planned(row: dict[str, Any]) -> bool:
    return row.get("status", PLANNED) == PLANNED


def _groups(rows: list[dict[str, Any]]) -> dict[tuple[str, str], list[Member]]:
    """Per day and planned multisport its parts."""
    out: dict[tuple[str, str], list[Member]] = {}
    for row in rows:
        found = part(row)
        if found is not None and found[0] != PAIR and _planned(row):
            out.setdefault((str(row["date"])[:10], found[0]), []).append(
                (found[1], str(row["id"]), str(row.get("sport") or ""))
            )
    return out


def _gaps(places: set[int]) -> set[int]:
    return set(range(1, max(places, default=0) + 1)) - places


def half_groups(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    touched: set[str],
    may_go: Callable[[str, str], bool] | None = None,
) -> list[dict[str, Any]]:
    """The combined workouts this change breaks: one that loses a part while every part left
    is untouched, one that gets a new hole in its order, and one with two parts in one place.
    ``touched``: the ids of the sessions that change. ``may_go(day, sport)``: whether a part of
    that sport may go all the same (a limit of the athlete pauses it)."""
    old, new = _groups(before), _groups(after)
    out = []
    for (day, group), parts in sorted(new.items()):
        had = old.get((day, group), [])
        places = [p[0] for p in parts]
        free = {p[0] for p in had if may_go and may_go(day, p[2])}
        lost = {p[0] for p in had} - set(places) - free
        halved = bool(lost) and len(had) > 1 and not touched & {p[1] for p in parts}
        hole = _gaps(set(places)) - _gaps({p[0] for p in had}) - free
        had_twice = len(had) - len({p[0] for p in had})
        twice = len(places) - len(set(places)) > had_twice
        if halved or hole or twice:
            text = LOSES.format(day=day)
            if halved:
                text += SMALLER
            elif twice:
                text = TWICE.format(day=day)
            out.append(
                {
                    "kind": GROUP,
                    "date": day,
                    "group": group,
                    "sessions": sorted(p[1] for p in parts),
                    "text": text,
                }
            )
    return out + _half_pairs(before, after, touched, may_go)


def after_changes(rows: list[dict[str, Any]], changes: dict[str, Any]) -> list[dict[str, Any]]:
    by_id = {str(r["id"]): r for r in rows}
    for item in changes.get("sessions") or []:
        ident = str(item["id"])
        if item["after"] is None:
            by_id.pop(ident, None)
        else:
            by_id[ident] = {**item["after"], "id": ident}
    return list(by_id.values())


def faults(
    rows: list[dict[str, Any]],
    changes: dict[str, Any],
    *,
    may_go: Callable[[str, str], bool] | None = None,
    method: Callable[[], Any] | None = None,
    by_stamp: Callable[[Any, Any], Any] | None = None,
) -> list[dict[str, Any]]:
    """What ``changes`` break in the plan whose sessions are ``rows``."""
    items = changes.get("sessions") or []
    touched = {str(item["id"]) for item in items}
    # Parts left out for want of equipment are the athlete's own choice.
    from vibesynergy.query import plan_revision

    left_out = {
        str(item["id"])
        for item in items
        if ((item["after"] or {}).get("workout") or {}).get(plan_revision.LEFT_OUT)
    }
    before = [r for r in rows if str(r["id"]) not in left_out]
    out = half_groups(before, after_changes(before, changes), touched, may_go)
    for item in items:
        after, was = item["after"], item["before"]
        if after is None or after.get("status", PLANNED) != PLANNED:
            continue
        lacks = lack(after, method, by_stamp)
        had = lack(was, method, by_stamp) if lacks and was else None
        if lacks and not (had and had[0] >= lacks[0]):
            out.append(
                {
                    "kind": STIMULUS,
                    "date": str(after["date"])[:10],
                    "sessions": [str(item["id"])],
                    "text": f"{after['name']} on {str(after['date'])[:10]} has {lacks[1]}",
                }
            )
    return out


def rows_on(conn: Any, plan_id: str, days: set[str]) -> list[dict[str, Any]]:
    """The stored sessions of these days, as this check reads them."""
    from sqlalchemy import select

    from vibesynergy.store.schema import plan_session

    s = plan_session.c
    return [
        dict(r)
        for r in conn.execute(
            select(s.id, s.date, s.slot, s.sport, s.status, s.version, s.workout).where(
                s.plan_id == plan_id, s.date.in_([date.fromisoformat(d) for d in sorted(days)])
            )
        ).mappings()
    ]


def days_of(changes: dict[str, Any]) -> set[str]:
    return {
        str(state["date"])[:10]
        for item in changes.get("sessions") or []
        for state in (item["before"], item["after"])
        if state
    }


def check(engine: Engine, conn: Any, plan_id: str, changes: dict[str, Any]) -> list[dict[str, Any]]:
    """What ``changes`` would break in the stored plan. A part of a sport that a limit of the
    athlete pauses that day may always go, whatever the change is for: a limit holds at once."""
    from vibesynergy.query import limits, template_season, workout_method
    from vibesynergy.query.plan import family

    days = days_of(changes)
    if not days:
        return []
    active = limits.active_rows(engine)

    def paused(day: str, sport: str) -> bool:
        return family(sport) in limits.paused_sports(active, date.fromisoformat(day))

    method = cache(lambda: workout_method.load(engine))
    by_stamp = template_season.Methods(engine)
    rows = rows_on(conn, plan_id, days)
    return faults(rows, changes, may_go=paused, method=method, by_stamp=by_stamp)


def refuse(engine: Engine, conn: Any, plan_id: str, changes: dict[str, Any]) -> None:
    """Raise ``Broken`` when ``changes`` would break the stored plan."""
    found = check(engine, conn, plan_id, changes)
    if found:
        raise Broken(found)
