"""What else is in the season of a plan from a template (docs/design/plan-templates.md, "What
real life adds"): mobility and core next to the training, the other races, and the events and
fixed moments.

Everything here is what the week calculation does, by its own functions, settings and
knowledge-base values (``plan_builder``); this module only lays it on the weeks of a template.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from datetime import date, timedelta
from typing import Any

from vibesynergy.query import template_events, template_races
from vibesynergy.query.workout_method import Method


class Light:
    """The mobility and core sessions (#126, #250) of a season from a template. They come on
    the days the workout method gives them, after everything else has its day, so no training
    moves or goes for them. Which one it is takes turns, and its exercises follow the
    standing agreements (``method`` holds them)."""

    def __init__(self, current: dict[str, Any], method: Method) -> None:
        from vibesynergy.query import plan_builder as pb

        self.current, self.method = current, method
        self.mobility, notes = pb._mobility_plan(current, method)  # pyright: ignore[reportPrivateUsage]
        self.core, more = pb._core_plan(current, method)  # pyright: ignore[reportPrivateUsage]
        self.said = notes + more
        self.short: dict[str, list[int]] = {"mobility": [], "core": []}

    def add(
        self,
        monday: date,
        sessions: list[dict[str, Any]],
        blocked: set[date],
        moments: Collection[tuple[date, template_races.Moment]] = (),
    ) -> list[dict[str, Any]]:
        """The week with its light sessions; ``blocked``: the days without any training. A
        fixed moment that counts as one stands for it and has its day (``moments``)."""
        from vibesynergy.query import equipment
        from vibesynergy.query import plan_builder as pb

        out = list(sessions)
        own = {k: {day for day, m in moments if m.kind == k} for k in ("mobility", "core")}
        strong = sum(m.kind == "strength" for _, m in moments)
        if self.mobility:
            wanted = max(self.mobility["per_week"] - len(own["mobility"]), 0)
            added, _ = pb._mobility_week(  # pyright: ignore[reportPrivateUsage]
                monday,
                out,
                self.current,
                {**self.mobility, "per_week": wanted},
                blocked | own["mobility"],
                self.method,
                0,
            )
            self._count("mobility", len(added), wanted)
            out += equipment.refit(added, self.method)  # as agreed, for their own day
        if self.core:
            wanted = max(self.core["per_week"] - len(own["core"]), 0)
            if self.core["strength_counts"]:  # their core work is in the strength already
                strong += sum(s["sport"] == "strength" for s in out)
                wanted = max(wanted - strong, 0)
            added, _ = pb._core_week(  # pyright: ignore[reportPrivateUsage]
                monday,
                out,
                self.current,
                {**self.core, "per_week": wanted},
                blocked | own["core"],
                self.method,
                0,
            )
            self._count("core", len(added), wanted)
            out += equipment.refit(added, self.method)  # as agreed, for their own day
        return out

    def _count(self, kind: str, placed: int, wanted: int) -> None:
        if placed < wanted:
            self.short[kind].append(placed)

    def notes(self) -> list[dict[str, Any]]:
        """How often and when they come, and in how many weeks fewer did fit."""
        from vibesynergy.query import plan_builder as pb

        out = list(self.said)
        for kind, light in (("mobility", self.mobility), ("core", self.core)):
            if light and self.short[kind]:
                out.append(pb.light_short(kind, light, self.short[kind]))
        return out


def races(
    engine: Any,
    current: dict[str, Any],
    method: Method,
    found: list[dict[str, Any]],
    goal: date,
    first: date,
    rules: dict[str, Any],
) -> tuple[tuple[template_races.Race, ...], list[dict[str, Any]]]:
    """The races before the goal as a season from ``first`` takes them, with what the season
    method and the training method say of a B and a C race, and a note per value they lack.
    One just before the season still asks for easy days in it, and an A race there for its
    recovery weeks."""
    from vibesynergy.query import plan_builder as pb
    from vibesynergy.query import plan_methods, season_method

    since = first - timedelta(days=pb.RACE_BEHIND_DAYS)
    found = [r for r in found if since <= r["date"] < goal]
    found = [r for r in found if r["priority"] != "A" or r["date"] < first]
    if not found:
        return (), []
    kb = season_method.load(engine)
    plan, _notes = plan_methods.season_plan(engine, current, method)
    kb = pb.method_kb(kb, plan) if plan is not None else kb
    lacking: set[str] = set()
    room = -(-int(rules["hours_between"]) // 24)
    out = template_races.races(kb, found, goal, room, lacking)
    return out, [pb.race_rule_note(rule) for rule in sorted(lacking)]


def events(
    engine: Any,
    current: dict[str, Any],
    method: Method,
    kb: dict[str, Any],
    goal: str,
    race: date,
    first: date,
    today: date,
    races: Collection[date],
    paused: Callable[[str, date], bool],
    no_holiday: bool = False,
) -> tuple[template_events.Events, list[tuple[date, template_races.Moment, dict[str, Any]]]]:
    """The events and fixed moments from ``first`` to the race as a season takes them, with per
    moment its day and its row (``plan_builder.fixed_moments``). ``races``: the days of the
    other races, which are that day's training; ``paused``: whether a limit pauses a sport on
    a day; ``no_holiday``: as if the athlete had planned no holiday (``races.is_holiday``)."""
    from vibesynergy.query import fixed_events, plan_methods, season_method
    from vibesynergy.query import plan_builder as pb
    from vibesynergy.query import races as own_races

    block = bool(kb["goals"][goal].get("block"))  # no race: its last day is one of the plan
    monday, last = race - timedelta(days=race.weekday()), race - timedelta(days=int(not block))
    rules = {**kb["rules"], **kb["goals"][goal].get("rules", {})}
    # One day before the season too: what it asks of the day after it.
    found = own_races.event_rows(engine, first - timedelta(days=1), last)
    if no_holiday:
        found = [event for event in found if not own_races.is_holiday(event)]
    seasons = season_method.load(engine) if found else {}
    off: set[date] = set()
    hard: set[date] = set()
    for event in found:
        until = date.fromisoformat(event["extra"]["end"])
        days = {event["date"] + timedelta(days=n) for n in range((until - event["date"]).days)}
        if not season_method.trains_on(seasons, event.get("event_kind") or ""):
            off |= days
        if (event.get("effect") or {}).get("hard_day") is True:
            hard |= days
    quiet, rest = pb.event_days(found)
    off |= rest
    plan, _notes = plan_methods.season_plan(engine, current, method)
    doubles = plan is None or plan.doubles()
    kinds, sport = pb.fixed_categories(method), kb["goals"][goal]["sport"]
    sports = ("swim", "ride", "run") if sport == "triathlon" else (sport,)
    placed = []
    for row in fixed_events.moments(engine, first, last, today) if found else []:
        day = date.fromisoformat(row["from"])
        week = day - timedelta(days=day.weekday())
        family = str(pb.FIXED_KINDS[row["kind"]].get("family") or "")
        if row["frequency"] == "optional" or day in off or day in races or day < first:
            continue
        kind = "race" if week == monday and not block else "load"
        if not pb._active(row, week, kind):  # pyright: ignore[reportPrivateUsage]
            continue
        own = family if family in sports else ""
        if own and paused(own, day):
            continue
        placed.append(
            (
                day,
                template_races.Moment(
                    day=(day - monday).days,
                    sport=own,
                    minutes=float(row["minutes"]),
                    load=row["load"],
                    stays=row["load"] == "easy" or row["frequency"] == "biweekly",
                    alone=not doubles,
                    counts=bool(row["counts_toward_hours"]),
                    kind=kinds.get(row["kind"], ""),
                    long=row["minutes"] >= rules.get(f"long_day_{family}_minutes", float("inf")),
                ),
                row,
            )
        )

    def numbers(days: set[date]) -> frozenset[int]:
        return frozenset((d - monday).days for d in days if first <= d <= last)

    out = template_events.Events(
        off=numbers(off),
        quiet=numbers(quiet),
        hard=numbers(hard),
        moments=tuple(m for _, m, _ in placed),
        room=-(-int(rules["hours_between"]) // 24),
        holiday=any(own_races.is_holiday(e) and e["extra"]["end"] > str(first) for e in found),
    )
    return out, placed
