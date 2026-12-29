"""Whether a season plan holds what its goal asks: the longest session of every sport of the
goal and the long bricks. What the goal asks is data in the knowledge base (``reach`` and
``max`` of ``[limits.<sport>.long]`` and ``[brick_pair.<distance>]``), never a number here.

The plan builder reads it twice: to try again with more room for the longest session, inside
the same hours and limits (``plan_builder._season_at``), and to refuse a plan that is not
whole (``plan_builder.apply``)."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, timedelta
from typing import Any

# A session's length is rounded to this many minutes: less than that is no gap.
ROUND_MIN = 5
LONG = "long"
BRICK = "brick"


def asks(
    table: dict[str, Any] | None,
    sports: Any,
    distance: str | None,
    frame: list[dict[str, Any]],
    plan: Any,
    scale: dict[str, float] | None = None,
) -> dict[str, float]:
    """Per sport the minutes its longest session has to reach before the taper: ``reach``
    times the most the KB allows in a load week. A sport without that rule, and a
    distance whose long session has no build-up in the KB (a 5k), asks nothing."""
    from vibesynergy.query import plan_builder

    out: dict[str, float] = {}
    loads = [w for w in frame if w["kind"] == "load"]
    for sport in sports:
        node = plan_builder._limit_node(table, sport, LONG, distance)  # pyright: ignore[reportPrivateUsage]
        grow = (node or {}).get("grow")
        if not isinstance(grow, dict) or not (grow.get("weeks") or grow.get("phases")):
            continue  # only a distance whose long session the KB builds up asks a length
        reach = (node or {}).get("reach")
        if not node or isinstance(reach, bool) or not isinstance(reach, (int, float)):
            continue
        tops = [
            plan_builder._limit_value(node.get("max"), plan_builder.week_keys(w, plan))  # pyright: ignore[reportPrivateUsage]
            for w in loads
        ]
        top = max((t for t in tops if t is not None), default=None)
        if top is not None:
            out[sport] = min(top, top * float(reach) * (scale or {}).get(sport, 1.0))
    return out


def _family(session: dict[str, Any]) -> str | None:
    from vibesynergy.query import plan_builder

    return plan_builder._family(session)  # pyright: ignore[reportPrivateUsage]


def longest(weeks: list[dict[str, Any]], sport: str) -> list[tuple[int, str]]:
    """The load weeks with the sport's own long session, the longest first: (minutes,
    Monday). A session eased for a race or a fixed moment is no build-up."""
    found = []
    for w in weeks:
        if w["kind"] != "load":
            continue
        mine = [
            int(s["minutes"])
            for s in w["sessions"]
            if s.get("role") == LONG
            and _family(s) == sport
            and not s.get("fixed")
            and not s.get("eased_for")
        ]
        if mine:
            found.append((max(mine), str(w["start"])))
    return sorted(found, key=lambda x: (-x[0], x[1]))


def _without_pool(weeks: list[dict[str, Any]]) -> int:
    """The longest swim of a load week that is left out for want of a pool (#256), in minutes.
    That is the athlete's own choice, so it counts as reached; it says nothing about a swim the
    plan would lack with the pool open as well."""
    return max(
        (
            int(s.get("minutes") or 0)
            for w in weeks
            if w.get("kind") in (None, "load")
            for s in w.get("left_out") or []
        ),
        default=0,
    )


def _stored_without_pool(
    engine: Any,
    plan_id: str,
    weeks: list[dict[str, Any]],
    changes: dict[str, Any] | None,
    race: str,
) -> int:
    """``_without_pool`` of the stored plan with ``changes`` laid over it: the longest swim that
    is marked as left out in a load week before the race."""
    from sqlalchemy import select

    from vibesynergy.query import plan_model, plan_revision
    from vibesynergy.query.plan import family
    from vibesynergy.store.schema import plan_session

    with engine.connect() as conn:
        rows = {
            str(r["id"]): dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == plan_model.SKIPPED,
                )
            ).mappings()
        }
    for item in (changes or {}).get("sessions") or []:
        rows.pop(str(item["id"]), None)
        if item["after"] is not None and item["after"].get("status") == plan_model.SKIPPED:
            rows[str(item["id"])] = item["after"]
    kinds = {r["monday"]: r.get("kind") for r in weeks}
    longest_one = 0
    for row in rows.values():
        when = day(row["date"])
        if (
            (row.get("workout") or {}).get(plan_revision.LEFT_OUT)
            and family(row.get("sport")) == "swim"
            and when < day(race)
            and kinds.get(when - timedelta(days=when.weekday())) in (None, "load")
        ):
            longest_one = max(longest_one, round((row.get("duration_s") or 0) / 60))
    return longest_one


def gaps(
    weeks: list[dict[str, Any]], wanted: dict[str, float], pair: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """What the weeks lack of the goal: per sport ``reached`` and ``asked`` minutes, and of
    the long bricks how many there are and how many it asks."""
    out: list[dict[str, Any]] = []
    for sport, want in sorted(wanted.items()):
        rows = longest(weeks, sport)
        got = rows[0][0] if rows else 0
        if sport == "swim":
            got = max(got, _without_pool(weeks))
        if got < want - ROUND_MIN:
            out.append({"what": LONG, "sport": sport, "reached": got, "asked": round(want)})
    if pair is not None and pair["made"] < pair["asked"]:
        out.append({"what": BRICK, "sport": None, "reached": pair["made"], "asked": pair["asked"]})
    return out


def unpaused(found: list[dict[str, Any]], paused: Collection[str]) -> list[dict[str, Any]]:
    """The gaps that count while a limit pauses these sports: one that rests asks nothing."""
    pair = not {"ride", "run"} & set(paused)
    return [g for g in found if (pair if g["what"] == BRICK else g["sport"] not in paused)]


def lack(found: list[dict[str, Any]]) -> float:
    """How far from the goal, as one number: the sum of what each gap lacks, as a share."""
    return sum(1 - g["reached"] / g["asked"] for g in found if g["asked"])


def day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


# --- a plan that is not whole is not stored -----------------------------------------------------


class NotWhole(ValueError):
    """The builder found no plan that holds what the goal asks: nothing is stored, the plan
    the athlete has stays. ``public()`` says what falls short, for the screen."""

    code = "not_whole"

    def __init__(self, found: list[dict[str, Any]], *, whole: bool, moments: list[str]) -> None:
        self.gaps = found
        self.whole = whole
        self.moments = moments
        super().__init__(_sentence(found, whole=whole, moments=moments))

    def public(self) -> dict[str, Any]:
        return {"gaps": self.gaps, "whole": self.whole, "moments": self.moments}


def _sentence(found: list[dict[str, Any]], *, whole: bool, moments: list[str]) -> str:
    parts = [
        f"long bricks: {g['reached']} of {g['asked']}"
        if g["what"] == BRICK
        else f"longest {g['sport']} {g['reached']} of {g['asked']} minutes"
        for g in found
    ]
    head = (
        "no plan stored: it would not hold what the goal asks"
        if whole
        else "no plan stored: it would be further from the goal than the plan there is"
    )
    fixes = "more hours a week, or another goal"
    if moments:
        fixes = f"more hours a week, a fixed moment that does not count ({', '.join(moments)}), "
        fixes += "or another goal"
    return f"{head} ({'; '.join(parts)}). The current plan stays. What helps: {fixes}."


def _rows(
    engine: Any, plan_id: str, changes: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The plan's weeks and sessions, done ones included, with ``changes`` laid over them."""
    from sqlalchemy import select

    from vibesynergy.query import plan_model, plan_revision
    from vibesynergy.store.schema import plan_session, plan_week

    with engine.connect() as conn:
        weeks = [
            dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id)
            ).mappings()
        ]
        sessions = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status != plan_model.SKIPPED,
                )
            ).mappings()
        ]
    if changes:
        weeks, sessions = plan_revision.overlay(weeks, sessions, changes)
    return weeks, sessions


def _reached(
    weeks: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    wanted: dict[str, float],
    pair: dict[str, Any] | None,
    race: str,
    without_pool: int = 0,
) -> list[dict[str, Any]]:
    """``gaps`` of a stored plan. A stored session has no role: the longest session of the
    sport before the taper stands for the long one, a fixed moment never does."""
    from vibesynergy.query import brick_pairs
    from vibesynergy.query.plan import family

    kinds = {r["monday"]: r.get("kind") for r in weeks}
    best: dict[str, int] = {}
    shaped: list[dict[str, Any]] = []
    for row in sessions:
        workout = row.get("workout") or {}
        stamp = workout.get("template") if isinstance(workout.get("template"), dict) else {}
        if (stamp or {}).get("id") == "fixed":
            continue
        sport = family(row.get("sport"))
        minutes = round((row.get("duration_s") or 0) / 60)
        shaped.append(
            {
                "date": day(row["date"]).isoformat(),
                "sport": sport,
                "minutes": minutes,
                "template": (stamp or {}).get("id"),
                "time": (stamp or {}).get("time"),
                "slot": row.get("slot"),
            }
        )
        when = day(row["date"])
        if when >= day(race):
            continue  # a plan that goes on after the race: too late to count for it
        if sport and kinds.get(when - timedelta(days=when.weekday())) in (None, "load"):
            best[sport] = max(best.get(sport, 0), minutes)
    out: list[dict[str, Any]] = []
    for sport, want in sorted(wanted.items()):
        got = best.get(sport, 0)
        if sport == "swim":
            got = max(got, without_pool)
        if got < want - ROUND_MIN:
            out.append({"what": LONG, "sport": sport, "reached": got, "asked": round(want)})
    if pair is not None:
        season = {"race_date": race, "weeks": [{"sessions": shaped}]}
        made, _why = brick_pairs.count(season, pair)
        if made < pair["count_min"]:
            asked = int(pair["count_min"])
            out.append({"what": BRICK, "sport": None, "reached": made, "asked": asked})
    return out


def further(new: list[dict[str, Any]], old: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The gaps of ``new`` that are not there, or smaller, in ``old``."""
    before = {(g["what"], g["sport"]): g["reached"] for g in old}
    out = []
    for g in new:
        had = before.get((g["what"], g["sport"]))
        slack = ROUND_MIN if g["what"] == LONG else 0
        if had is None or g["reached"] < had - slack:
            out.append(g)
    return out


# A change of one of these is another goal: the plan for it is whole or it is not made.
GOAL_KEYS = frozenset({"goal", "distance", "sport", "custom"})


def goal_changed(cause: dict[str, Any] | None) -> bool:
    """Whether the change behind a revision is another goal."""
    return any(
        GOAL_KEYS & {str(k) for k in item.get("settings") or []}
        for item in (cause or {}).get("items") or []
        if isinstance(item, dict)
    )


def refuse(
    engine: Any,
    plan_id: str,
    season: dict[str, Any],
    changes: dict[str, Any],
    *,
    today: date,
    since: date,
    whole: bool,
) -> None:
    """Raise ``NotWhole`` when the plan with ``changes`` may not be stored. ``whole``: a new
    or rebuilt plan holds all the goal asks. Otherwise (a race, a setting) it comes no
    further from the goal than the plan there is; a first plan is always a new one. A sport
    the athlete paused with a limit asks nothing: a limit holds at once. ``since``: the first
    day the change touches; a moment that ended before it is no way out."""
    from vibesynergy.query import fixed_events, limits

    goal = season.get("goal") or {}
    paused = limits.paused_sports(limits.active_rows(engine), today)
    wanted = {k: v for k, v in (goal.get("asks") or {}).items() if k not in paused}
    pair = goal.get("pair") if not {"ride", "run"} & set(paused) else None
    if not wanted and pair is None:
        return
    weeks, sessions = _rows(engine, plan_id, None)
    race = str(season["race_date"])
    new_weeks, new_sessions = _rows(engine, plan_id, changes)
    no_pool = _stored_without_pool(engine, plan_id, new_weeks, changes, race)
    found = _reached(new_weeks, new_sessions, wanted, pair, race, no_pool)
    if not found:
        return
    whole = whole or not sessions
    if not whole:
        had_no_pool = _stored_without_pool(engine, plan_id, weeks, None, race)
        found = further(found, _reached(weeks, sessions, wanted, pair, race, had_no_pool))
    if not found:
        return
    names = {
        str(m["name"])
        for m in fixed_events.moments(engine, max(today, since), day(race), today)
        if m.get("counts_toward_hours") is not False and m.get("name")
    }
    raise NotWhole(found, whole=whole, moments=sorted(names)[:3])
