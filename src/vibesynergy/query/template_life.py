"""What else is in the season of a plan from a template (docs/design/plan-templates.md, "What
real life adds"): mobility and core next to the training.

Everything here is what the week calculation does, by its own functions, settings and
knowledge-base values (``plan_builder``); this module only lays it on the weeks of a template.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from vibesynergy.query import template_races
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
        self, monday: date, sessions: list[dict[str, Any]], blocked: set[date]
    ) -> list[dict[str, Any]]:
        """The week with its light sessions; ``blocked``: the days without any training."""
        from vibesynergy.query import equipment
        from vibesynergy.query import plan_builder as pb

        out = list(sessions)
        if self.mobility:
            added, _ = pb._mobility_week(  # pyright: ignore[reportPrivateUsage]
                monday, out, self.current, self.mobility, blocked, self.method, 0
            )
            self._count("mobility", len(added), self.mobility["per_week"])
            out += equipment.refit(added, self.method)  # as agreed, for their own day
        if self.core:
            wanted = self.core["per_week"]
            if self.core["strength_counts"]:  # their core work is in the strength already
                wanted = max(wanted - sum(s["sport"] == "strength" for s in out), 0)
            added, _ = pb._core_week(  # pyright: ignore[reportPrivateUsage]
                monday,
                out,
                self.current,
                {**self.core, "per_week": wanted},
                blocked,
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
