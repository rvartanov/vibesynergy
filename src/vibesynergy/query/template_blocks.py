"""Race blocks in the season of a plan template (docs/design/plan-templates.md, "What real life
adds"): the training for a B or C race in a sport the season does not train.

What a block holds, how many of a week's hours it may take and what it says when it does not
fit is the week calculation's (``race_blocks``, ``plan_builder``), with the values of the season
method's ``[blocks]``. So a block takes its share of the hours the athlete has in a week, which
rise from the training of the last weeks to their most, not of the template's own minutes. The
template gives the weeks, lends the minutes from its easy training
(``template_events.Events.lent``), and the block's sessions come on its days last."""

from __future__ import annotations

import math
from collections.abc import Collection
from datetime import date, timedelta
from typing import Any

from vibesynergy.query.template_races import DAYS, Week
from vibesynergy.query.workout_method import Method


def begin_of(
    engine: Any, current: dict[str, Any], kb: dict[str, Any], today: date, first: date, main: str
) -> dict[str, Any] | None:
    """Where the hours of a season from ``first`` begin and how fast they may rise
    (``recent_start``), or None without training to build on."""
    from vibesynergy.query import recent_start

    begin, _info, _notes = recent_start.start_point(engine, current, kb, today, first, [main])
    return {k: begin[k] for k in ("first_hours", "ramp", "block_ramp")} if begin else None


class Blocks:
    """The race blocks of one season. ``main``: its own sport; ``side``: its other races."""

    def __init__(
        self,
        engine: Any,
        current: dict[str, Any],
        method: Method,
        side: list[dict[str, Any]],
        main: str,
    ) -> None:
        from vibesynergy.query import plan_builder as pb
        from vibesynergy.query import plan_methods, plan_templates, race_blocks, season_method

        self.current, self.method, self.main = current, method, main
        self.side = [r for r in side if r.get("priority") in ("B", "C")]
        self.sessions: list[list[tuple[str, dict[str, Any]]]] = []
        self.items: list[dict[str, dict[str, Any]]] = []
        self.found: dict[str, Any] = {"blocks": [], "sports": [], "notes": []}
        self.lacking: set[str] = set()
        self.methods: dict[str, Any] = {}
        self.on = any(r.get("sport") != main for r in self.side)
        if not self.on:
            return
        self.kb = season_method.load(engine)
        self.methods = dict(current.get("sport_methods") or {})
        for r in self.side:
            sport = race_blocks.sport_of(r)
            if sport in (None, main) or not race_blocks.wanted(current, str(sport)):
                continue
            suggested = race_blocks.suggested_method(engine, current, str(sport), self.kb)
            if suggested:
                self.methods.setdefault(str(sport), suggested)
        chosen = {**current, "sport_methods": self.methods}
        self.plan, _notes = plan_methods.season_plan(engine, chosen, method)
        if self.plan is not None:
            self.kb = pb.method_kb(self.kb, self.plan)
            self.values = pb._method_values(self.kb, self.plan)  # pyright: ignore[reportPrivateUsage]
        else:
            self.values = pb._kb_values(self.kb)  # pyright: ignore[reportPrivateUsage]
        gap = self.plan.min_gap_days if self.plan is not None else 0
        # Two hard days are as far apart as the template's own are.
        room = math.ceil(plan_templates.load(engine)["rules"]["hours_between"] / 24)
        self.gap = max(gap or race_blocks.hard_gap_days(self.kb) or 1, room)

    def hours(self, weeks: list[dict[str, Any]], begin: dict[str, Any] | None) -> list[float]:
        """The hours of each week as the week calculation has them: from what the athlete did in
        the weeks before the season (``begin``, see ``begin_of``), else the least they chose, up
        to their most."""
        from vibesynergy.query import plan_builder as pb

        high = pb.high_hours(self.current)
        low = float(self.current.get("hours_min") or 6)
        kinds = [(w["phase"], "load" if w["kind"] == "peak" else w["kind"]) for w in weeks]
        return pb._hours(kinds, min(low, high), high, self.values, begin)  # pyright: ignore[reportPrivateUsage]

    def lend(
        self, first: date, kinds: list[str], room: list[float]
    ) -> tuple[tuple[int, float], ...]:
        """Makes the sessions of the blocks for the weeks from ``first`` with these ``kinds``, and
        gives per week, in weeks to the race, the minutes they take: a share of the ``room``, the
        minutes the athlete has in that week."""
        from vibesynergy.query import plan_builder as pb
        from vibesynergy.query import race_blocks

        if not self.on:
            return ()
        frame = [
            {"monday": first + timedelta(days=7 * n), "kind": "load" if kind == "peak" else kind}
            for n, kind in enumerate(kinds)
        ]
        self.lacking = set()
        self.found = race_blocks.layout(self.kb, self.current, self.side, frame, {self.main})
        self.items, self.sessions = self.found["weeks"], []
        by_key = {b["key"]: b for b in self.found["blocks"]}
        out = []
        for n, (week, items) in enumerate(zip(frame, self.items, strict=True)):
            made, took, ratios = pb._block_week(  # pyright: ignore[reportPrivateUsage]
                week["monday"],
                items,
                room[n] / 60,
                self.kb,
                self.plan,
                self.method,
                self.lacking,
                self.values["recovery_share"] if week["kind"] == "recovery" else 1.0,
                week["kind"] == "load",
            )
            self.sessions.append(made)
            for key, ratio in ratios.items():
                block = by_key[key]
                block["needed_ratio"] = max(block["needed_ratio"], ratio)
                block["fits"] = block["fits"] and ratio <= 1.0
            for sport, value in took.items():
                block = by_key[items[sport]["key"]]
                block["borrowed_hours"] = max(block["borrowed_hours"], round(value / 15) / 4)
            if total := sum(took.values()):
                out.append((len(frame) - 1 - n, total))
        return tuple(out)

    def add(
        self,
        n: int,
        monday: date,
        sessions: list[dict[str, Any]],
        near: Week,
        hard: Collection[date] = (),
    ) -> list[dict[str, Any]]:
        """Week ``n`` with its block sessions: on the athlete's days, never on a race day or a
        day away, beside the key and long sessions only when no other day is left, and with a
        day without training as long as the week has one. ``hard``: the hard days
        of the season by the template's own rule, also those just before and after this week."""
        from vibesynergy.query import plan_builder as pb

        if not self.on or n >= len(self.sessions) or not self.sessions[n]:
            return sessions
        block = self.sessions[n]
        rest = set(pb.rest_days(self.current))
        held = {(date.fromisoformat(s["date"]) - monday).days: s for s in sessions}
        shut = {DAYS.index(d) for d in near.shut | near.away}
        days = [d for d in range(7) if d not in rest | shut]
        empty = [d for d in range(7) if d not in held and d not in shut]
        if len(empty) == 1:  # the week keeps the day off it has
            days = [d for d in days if d != empty[0]]
        elif empty and len(days) > len(block) and set(empty) <= set(days):
            days.remove(empty[0])
        main = {
            (date.fromisoformat(s["date"]) - monday).days
            for s in sessions
            if s.get("role") in ("long", "key1", "key2", "test")
        }
        if len(calm := [d for d in days if d not in main]) >= len(block):
            days = calm
        if not days:
            return sessions
        # No hard session in the easy days around a race or a hard day either.
        closed = [monday + timedelta(days=DAYS.index(d)) for d in near.closed]
        beside = [d for d in hard if not 0 <= (d - monday).days < 7]
        around = [{"date": d.isoformat(), "load": "hard"} for d in (*closed, *beside)]
        # A template's own rule says what is hard: a tempo session too, whose load is moderate.
        own = [
            {**x, "load": "hard"} if date.fromisoformat(x["date"]) in hard else x for x in sessions
        ]
        last = {
            sport: (item["race"]["date"] - monday).days - 1
            for sport, item in self.items[n].items()
            if item["stage"] == "race"
        }
        return sessions + pb._block_days(  # pyright: ignore[reportPrivateUsage]
            monday,
            block,
            [*own, *({**x, "sport": self.main} for x in around)],
            {**self.current, "training_days": days},
            self.gap,
            last,
            self.method,
        )

    def count_eased(self, weeks: list[dict[str, Any]]) -> None:
        """Counts per block the specific sessions that the hard days left no room for."""
        by_key = {b["key"]: b for b in self.found["blocks"]}
        for s in (s for w in weeks if w["kind"] == "load" for s in w["sessions"]):
            eased = s.get("block") and s.get("eased_for") == "hard_days"
            if eased and s["block_stage"] == "sharpen":
                by_key[s["block"]]["eased_specific"] += 1

    def notes(self, language: str) -> list[dict[str, Any]]:
        """What the week calculation says about its blocks: a line for each, and the choices
        for one that does not fit."""
        from vibesynergy import i18n
        from vibesynergy.query import plan_texts, race_blocks

        blocks = self.found["blocks"]
        out = list(self.found["notes"])
        out += [{"kind": "kb_rule_missing", "rule": rule} for rule in sorted(self.lacking)]
        out += race_blocks.finish_notes(blocks, self.current)
        for b in blocks:
            b["text"] = plan_texts.block_line(b["race"], b, i18n.translator(language))
            held = {k: b.get(k) for k in race_blocks.SUMMARY_KEYS}
            out.append(
                plan_texts.with_text({"kind": "block_plan", "race": b["race"], "block": held})
            )
        return out
