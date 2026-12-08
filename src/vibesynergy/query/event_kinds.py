"""What each kind of event does to the plan: coaching content, from the knowledge base.

The kinds themselves are in ``race_events.EVENT_KINDS``; what each one means for the load
lives in the KB article ``event-kinds`` (the owner's model of 07-12-2026), one fenced
``toml`` block like the season method. Per kind, ``[kinds.<kind>]``:

- ``load``: how heavy the event itself counts as training load (``easy``, ``moderate`` or
  ``hard``); without it the event is no load of its own (unless it carries a workout);
- ``hard_day``: whether it counts as one of the week's hard days;
- ``day_after``: ``normal``, ``easy`` (no hard session the day after) or ``rest``.

Whether a kind has planned sessions on its days stays in the season method
(``[events.<kind>] train``, ``season_method.trains_on``). There is no seed in code: until
the article is there every value is None, and ``missing`` names the rule.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import season_method

SLUG = "event-kinds"
LOADS = ("easy", "moderate", "hard")
DAYS_AFTER = ("normal", "easy", "rest")
# The values of one kind, in the order ``missing`` names them.
KEYS = ("load", "hard_day", "day_after")


def load(engine: Engine | None) -> dict[str, Any]:
    """The article's tables plus ``_version`` (None without the article)."""
    from vibesynergy.store.schema import kb_article

    if engine is None:
        return {"_version": None}

    with engine.connect() as conn:
        row = conn.execute(select(kb_article).where(kb_article.c.slug == SLUG)).mappings().first()
    if row is None or row["status"] != "active":
        return {"_version": None}
    return {**season_method.parse(row["body_md"]), "_version": row["version"]}


def _table(kinds: dict[str, Any], kind: str) -> dict[str, Any] | None:
    table = kinds.get("kinds") if isinstance(kinds, dict) else None
    found = table.get(kind) if isinstance(table, dict) else None
    return found if isinstance(found, dict) else None


def rule(kinds: dict[str, Any], kind: str) -> dict[str, Any]:
    """``load``, ``hard_day`` and ``day_after`` of ``kind``; None for a value the article
    does not have (or has in another shape)."""
    found = _table(kinds, kind) or {}
    level = found.get("load")
    hard = found.get("hard_day")
    after = found.get("day_after")
    return {
        "load": level if level in LOADS else None,
        "hard_day": hard if isinstance(hard, bool) else None,
        "day_after": after if after in DAYS_AFTER else None,
    }


def missing(kinds: dict[str, Any], kind: str) -> str | None:
    """The first rule of ``kind`` the article does not have, as ``kinds.<kind>.<key>``: a
    kind without its table at all names the table. ``load`` may be left out on purpose (no
    load of its own), so only a table without any value counts as missing."""
    found = _table(kinds, kind)
    if found is None:
        return f"kinds.{kind}"
    values = rule(kinds, kind)
    for key in KEYS[1:]:
        if values[key] is None:
            return f"kinds.{kind}.{key}"
    return None
