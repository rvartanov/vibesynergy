"""A race's A/B/C priority, set on VibeSynergy's own race (``races``, #111).

The portal and the MCP name a race by the ``source`` and ``source_id`` of its calendar row:
``vibesynergy`` and the race id. A Garmin or intervals.icu id of a race's copy is accepted
too and resolves to that race. The old ``race_priority`` table is no longer read.

A priority is a race change like any other (#229): it goes through ``race_events.change``,
so it has a reason, a revertable snapshot on the audit log and a "Plan change" on the coach
feed, and the replan fingerprint sees it. Who may set it without the athlete's yes is
decided before this module (``plan_proposals.gate``): the athlete's own change in the
portal or through his own agent writes at once, an AI coach's own change is a proposal.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine

from vibesynergy.query import race_events, races

PRIORITIES = races.PRIORITIES


def race_id(engine: Engine, source: str, source_id: str) -> str:
    """The race a calendar row names; ``LookupError`` when there is none."""
    found = races.resolve(engine, source, source_id)
    if found is None:
        raise LookupError("race not found")
    return found


def default_reason(priority: str | None) -> str:
    return f"priority set to {priority}" if priority else "priority cleared"


def set_priority(
    engine: Engine,
    source: str,
    source_id: str,
    priority: str | None,
    *,
    reason: str | None = None,
    author: str = "portal",
) -> dict[str, Any]:
    """Set (or with None clear) one race's priority, with an audit row and a feed entry.

    Raises ``ValueError`` for a letter that is no priority and ``LookupError`` when the
    race is not found. ``audit_id`` in the answer undoes it (``race_events.revert``); it is
    None when the race already had this priority."""
    if priority is not None and priority not in PRIORITIES:
        raise ValueError("priority must be A, B, C or null")
    ident = race_id(engine, source, source_id)
    out = race_events.change(
        engine,
        ident,
        {"priority": priority or ""},  # "" clears; None would keep the letter
        reason=(reason or "").strip() or default_reason(priority),
        author=author,
        expect=races.RACE,
    )
    shown = out["race"]
    return {
        "source": races.SOURCE,
        "source_id": ident,
        "name": shown["name"],
        "date": shown["date"],
        "priority": shown["priority"],
        "audit_id": out["audit_id"],
    }


def describe(engine: Engine, source: str, source_id: str, priority: str | None) -> dict[str, Any]:
    """What a proposed priority change would do, checked without writing
    (``plan_proposals``)."""
    if priority is not None and priority not in PRIORITIES:
        raise race_events.RaceError("priority must be A, B, C or null")
    try:
        ident = race_id(engine, source, source_id)
    except LookupError as exc:
        raise race_events.RaceError(f"race not found: {source} {source_id}") from exc
    return race_events.describe(engine, "update", {"race_id": ident, "priority": priority or ""})
