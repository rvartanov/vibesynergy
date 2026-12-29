"""What a share link reads of the coach pages: the knowledge and the messages, without what
belongs to the owner's own coach settings (``portal/share.py`` names the pages)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import knowledge
from vibesynergy.query.coach_profiles import TOPIC
from vibesynergy.store.schema import kb_article, kb_article_revision

# What the tasks page shows of a task; how it is carried out stays with the owner.
TASK_FIELDS = ("id", "title", "schedule", "days", "due", "on", "last_run", "missing")


def settings_slugs(engine: Engine) -> frozenset[str]:
    """The articles that are a setting of the owner: the own version of a coach profile,
    also one no longer in use or since filed elsewhere."""
    now = select(kb_article.c.slug).where(
        kb_article.c.topic == TOPIC, kb_article.c.layer == knowledge.PRIVATE
    )
    before = (
        select(kb_article.c.slug)
        .join(kb_article_revision, kb_article_revision.c.article_id == kb_article.c.id)
        .where(kb_article_revision.c.topic == TOPIC, kb_article.c.layer == knowledge.PRIVATE)
    )
    with engine.connect() as conn:
        return frozenset(conn.execute(now.union(before)).scalars())


def _names(value: Any, slugs: frozenset[str]) -> bool:
    """Whether this item is about one of ``slugs``; a list inside it is looked at by itself."""
    if isinstance(value, dict):
        return any(_names(inner, slugs) for inner in value.values())
    return isinstance(value, str) and value in slugs


def _without(value: Any, slugs: frozenset[str]) -> Any:
    if isinstance(value, dict):
        return {key: _without(inner, slugs) for key, inner in value.items()}
    if isinstance(value, list):
        return [_without(item, slugs) for item in value if not _names(item, slugs)]
    return value


def reading(engine: Engine, data: Any, *, one: bool = False) -> Any:
    """``data`` for a share link: every item of a list that is about a setting of the owner is
    left out. ``one``: the answer is one article or message; LookupError when it is about one."""
    slugs = settings_slugs(engine)
    if one and _names(data, slugs):
        raise LookupError("not part of this shared view")
    return _without(data, slugs)


def tasks(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key: row.get(key) for key in TASK_FIELDS} for row in rows]
