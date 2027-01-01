"""What the plan form asks first (#1189): the goals and, per goal, the training methods, each
with whether there is a plan template for it and else why not. Codes; the page makes the
sentences. ``lacks`` is what a template cannot hold, in words: the athlete chooses what
happens with it before a plan is made. ``method``: the one the knowledge base puts first.

A ride does not say what kind of race it is: a criterium can be as short as a time trial. Its
``kinds`` are the goals there are for a ride, each with its own methods, and ``kind`` the one
to begin with: the athlete's own, else ``plan_builder.ride_kind``.

``under_way``: the plan there is goes on for that goal and method, so new answers about the
start have no effect on it unless it starts again. Nothing is written."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import plan_blocks
from vibesynergy.query import plan_templates as pt
from vibesynergy.query import template_season as ts

# What makes a goal impossible for a template, whatever the settings: the goal is grey.
NEVER = (ts.GOAL, ts.TOO_CLOSE, ts.TOO_FAR)


def races_of(
    engine: Engine, data_dir: Any, today: date, language: str = "en"
) -> list[dict[str, Any]]:
    """The races to come as goals of the form, each with its methods."""
    from vibesynergy.query import plan_builder, plan_methods

    info = plan_builder.settings(engine, data_dir, today, language)
    return _goals(engine, info, today, language, plan_methods.definitions(engine))


def _goals(
    engine: Engine, info: dict[str, Any], today: date, language: str, known: dict[str, Any]
) -> list[dict[str, Any]]:
    from vibesynergy.query import plan_builder, plan_methods, plan_texts, races, workout_method

    kb, now = pt.load(engine), info["settings"]
    workout = workout_method.load(engine)

    def asks(race: dict[str, Any], follows: dict[str, Any]) -> dict[str, Any]:
        """What the form says about a race once its sport and distance are known."""
        base = {k: v for k, v in now.items() if k not in ("custom", "distance", "sport", "type")}
        current = {**base, "type": "road", **follows, "goal": {"race": race["source_id"]}}
        goal = ts._goal(kb, current)  # pyright: ignore[reportPrivateUsage]
        row: dict[str, Any] = {
            "distance": follows.get("distance"),
            "reason": None if goal else ts.GOAL,
            "lacks": None,
            "method": None,
            "methods": [],
        }
        if goal is None:
            return row
        offered = plan_methods.offered(
            engine, current["sport"], current.get("distance"), workout, known, language
        )
        for m in offered:
            if not m["season"]:
                continue
            fits = ts.has_template(kb, goal, m["id"])
            asked = {**current, "method": m["id"]}
            running = ts.under_way(engine, today, asked, race["date"]) if fits else None
            row["methods"].append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "reason": None if fits else ts.METHOD,
                    "under_way": running
                    and {
                        "since": running["first"],
                        "template": running["kind"] == ts.TEMPLATE,
                    },
                }
            )
        fits = [m["id"] for m in row["methods"] if m["reason"] is None]
        # The knowledge base says which one suits most athletes for this goal.
        best = kb["goals"][goal].get("first_choice")
        first = row["method"] = best if best in fits else next(iter(fits), None)
        if first is None:
            row["reason"] = ts.METHOD
            return row
        codes = ts.unfit(engine, kb, {**info, "settings": {**current, "method": first}}, today)
        row["reason"] = next((c for c in codes if c in NEVER), None)
        if codes and row["reason"] is None:
            row["lacks"] = plan_texts.unfit(codes, language)
        return row

    goals = []
    for race in races.rows(engine, today, since=today):
        follows = plan_builder.race_settings(race)
        kinds = [
            {"id": g["race"], **asks(race, {**follows, "distance": g["race"]})}
            for g in kb["goals"].values()
            if g["sport"] == follows.get("sport") == "ride"
        ]
        kind = None
        if kinds:
            own = (
                now.get("distance")
                if (now.get("goal") or {}).get("race") == race["source_id"]
                else None
            )
            ids = [k["id"] for k in kinds]
            kind = own if own in ids else plan_builder.ride_kind(engine, race)
            kind = kind if kind in ids else ids[0]
        found = next((k for k in kinds if k["id"] == kind), None) or asks(race, follows)
        goals.append(
            {
                **found,
                "id": race["source_id"],
                "name": race["title"],
                "date": race["date"].isoformat(),
                "sport": follows.get("sport"),
                "kind": kind,
                "kinds": kinds,
            }
        )
    return goals


def form(engine: Engine, data_dir: Any, today: date, language: str) -> dict[str, Any]:
    from vibesynergy.query import plan_builder, plan_methods, plan_next_block, ready_plans

    info = plan_builder.settings(engine, data_dir, today, language)
    known, now = plan_methods.definitions(engine), info["settings"]
    plans = ready_plans.load()
    return {
        "goals": _goals(engine, info, today, language, known),
        # Without a race: blocks of some weeks with a test, in one sport (``plan_blocks``).
        "blocks": plan_blocks.form(engine, info, today, language, known),
        # On a plan without a race: what can come after it (``plan_next_block``).
        "offer": plan_next_block.offer(engine, data_dir, today, language),
        "goal": (now.get("goal") or {}).get("race") or plan_blocks.form_goal(now),
        "method": now.get("method"),
        # The ready-made plans without a race: a first base on the bike, and learning to run.
        "ready": [
            {
                "id": ident,
                "name": plan["name"][language],
                "summary": plan["summary"][language],
                # A fixed base: the form says that a block makes one fitted to the athlete.
                "base": plan["goal"] == "base",
            }
            for ident, plan in plans.items()
            if plan["goal"] not in ("10k", "half")
        ],
        "start": ts.next_start(today).isoformat(),
        "today": today.isoformat(),
    }
