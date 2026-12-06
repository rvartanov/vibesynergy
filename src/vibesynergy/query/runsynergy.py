"""What VibeSynergy holds from RunSynergy (#166), for the pages, the AI coach and the MCP.

* **Group trainings** (``planned_item`` kind ``group_training``), from the calendar link and
  the MCP link merged without duplicates. ``role`` follows RunSynergy per running group:
  ``coach`` (or assistant) for the trainings he gives, ``runner`` for the ones he joins.
* **Results** (``runsynergy_item`` kind ``result``): his own Cooper tests and race results.
* **Messages** (kind ``message``): group messages and his own talks with the group coach. Private:
  shown to him in Waiting for you and through his own MCP, never in public texts.

Other runners' data is never read: the runner tools only give his own.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.sources.runsynergy import MESSAGE_DAYS
from vibesynergy.store.schema import planned_item, runsynergy_item

SOURCE = "runsynergy"
COACH_ROLES = {"coach", "assistent", "assistent-coach", "assistant"}
MESSAGE_NOTICE_DAYS = 7
TEXT_MAX = 400


def role_of(extra: dict[str, Any]) -> str:
    """``coach`` for a training he gives, ``runner`` for one he joins."""
    return "coach" if str(extra.get("rol") or "").casefold() in COACH_ROLES else "runner"


def group_trainings(engine: Engine, start: date, end: date) -> list[dict[str, Any]]:
    """Every RunSynergy training in the window, in date order, with his role in it."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(planned_item)
            .where(
                planned_item.c.source == SOURCE,
                planned_item.c.kind == "group_training",
                planned_item.c.date.between(start, end),
            )
            .order_by(planned_item.c.date)
        ).mappings()
        out = []
        for row in rows:
            extra = dict(row["extra"] or {})
            out.append(
                {
                    "date": row["date"].isoformat(),
                    "start": extra.get("start"),
                    "club": extra.get("club"),
                    "role": role_of(extra),
                    "kind": extra.get("soort") or "groep",
                    "title": row["title"],
                    "core": extra.get("kern"),
                    "cancelled": bool(extra.get("cancelled")),
                    "via": "mcp" if extra.get("via") == "mcp" else "calendar_link",
                }
            )
    out.sort(key=lambda g: (g["date"], g["start"] or ""))
    return out


def _items(engine: Engine, kind: str, start: date, end: date) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(runsynergy_item)
            .where(
                runsynergy_item.c.kind == kind,
                runsynergy_item.c.date.between(start, end),
            )
            .order_by(runsynergy_item.c.date.desc())
        ).mappings()
        return [dict(r) for r in rows]


def results(engine: Engine, start: date, end: date) -> list[dict[str, Any]]:
    """His own Cooper tests and race results, newest first, with the source shown."""
    return [
        {
            "date": r["date"].isoformat(),
            "club": r["club"],
            "name": r["title"],
            "kind": (r["extra"] or {}).get("soort"),
            "metres": (r["extra"] or {}).get("meters"),
            "time": (r["extra"] or {}).get("tijd"),
            "source": "RunSynergy",
        }
        for r in _items(engine, "result", start, end)
    ]


def messages(
    engine: Engine, start: date, end: date, *, today: date | None = None
) -> list[dict[str, Any]]:
    """Group messages and his talks with the group coach, newest first. Private. A message
    is kept for :data:`MESSAGE_DAYS` days from its own date, also when no sync replaced it."""
    oldest = (today or date.today()) - timedelta(days=MESSAGE_DAYS)
    out = []
    for r in _items(engine, "message", max(start, oldest), end):
        extra = r["extra"] or {}
        text = str(extra.get("text") or "")
        out.append(
            {
                "date": r["date"].isoformat(),
                "at": extra.get("at"),
                "club": r["club"],
                "thread": extra.get("thread"),
                "with": r["title"],
                "from": extra.get("from"),
                "mine": bool(extra.get("mine")),
                "text": text if len(text) <= TEXT_MAX else text[: TEXT_MAX - 1] + "…",
                "private": True,
            }
        )
    out.sort(key=lambda m: m["at"] or m["date"], reverse=True)
    return out


def message_notices(engine: Engine, today: date) -> list[dict[str, Any]]:
    """Messages to him from the last few days, for Waiting for you (read only)."""
    start = today - timedelta(days=MESSAGE_NOTICE_DAYS)
    return [
        {
            "kind": "runsynergy_message",
            "date": m["date"],
            "club": m["club"],
            "from": m["from"],
            "thread": m["thread"],
            "text": m["text"],
            "link": "#/settings/sources",
        }
        for m in messages(engine, start, today, today=today)
        if not m["mine"]
    ]


def for_day(engine: Engine, day: date) -> dict[str, Any] | None:
    """The day's RunSynergy trainings and results (no messages); None when there is none."""
    trainings = group_trainings(engine, day, day)
    found = results(engine, day, day)
    if not trainings and not found:
        return None
    return {"group_trainings": trainings, "results": found}
