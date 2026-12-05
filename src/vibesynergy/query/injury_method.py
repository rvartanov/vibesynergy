"""The injury method: which sports and exercises load a body region, from the KB (#328).

Coaching values never come from code. The per-complaint assessment (``injury_assessment``)
reads them from the knowledge-base article ``injury-method``: one fenced ``toml`` block, like
the season method (#229) and the workout method (#142). The athlete applies the article and
every change to it. There is no seed in code: until the article is there, ``load`` returns
an empty method and the assessment keeps the old, strict outcome (rest for the whole day)
and names the missing rule.

The tables it reads:

- ``[scoped]``: ``max_pain``, the highest pain score (0-10) for which short, intermittent,
  movement-specific pain may restrict only the sports that load the region instead of the
  whole day. Above it, or without it, the whole day rests.
- ``[regions.<body_part>]`` (a body part of ``journal.BODY_PARTS``): ``sports``, the sport
  families that load it (``run``, ``ride``, ``swim``, ``walk``, ``strength``, ``core``,
  ``mobility``; see ``plan.family``), and ``exercises``, exercises to leave out (free
  text, shown as written). A region without a table is not known: the whole day rests.
- ``[resume]``: ``en`` and ``nl``, what must be true before the restricted sports return.
  Without it the advice says the knowledge base has no rule yet and points to a
  physiotherapist or doctor.
"""

from __future__ import annotations

import re
import tomllib
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

SLUG = "injury-method"
_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)
# The sport families a region may name (``plan.family``); anything else is ignored.
FAMILIES = ("run", "ride", "swim", "walk", "strength", "core", "mobility")


def article(engine: Engine | None) -> dict[str, Any] | None:
    """The active ``injury-method`` article (slug, version, body), or None."""
    if engine is None:
        return None
    from vibesynergy.store.schema import kb_article

    with engine.connect() as conn:
        row = conn.execute(select(kb_article).where(kb_article.c.slug == SLUG)).mappings().first()
    if row is None or row["status"] != "active":
        return None
    return dict(row)


def parse(body_md: str | None) -> dict[str, Any]:
    """The block's tables; empty when the article has no block or it is not TOML."""
    found = _BLOCK.search(body_md or "")
    if found is None:
        return {}
    try:
        data = tomllib.loads(found.group(1))
    except tomllib.TOMLDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def load(engine: Engine | None) -> dict[str, Any]:
    """The injury method in use: the article's tables plus ``_version`` (None without one)."""
    try:
        found = article(engine)
    except Exception:  # a database without the KB tables (an old test fixture)
        found = None
    if found is None:
        return {"_version": None}
    return {**parse(found["body_md"]), "_version": found["version"]}


def max_pain(method: dict[str, Any] | None) -> int | None:
    """``[scoped] max_pain``, or None when the article does not have it."""
    table = (method or {}).get("scoped")
    value = table.get("max_pain") if isinstance(table, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 10:
        return None
    return int(value)


def region(method: dict[str, Any] | None, body_part: str | None) -> dict[str, Any] | None:
    """What loads ``body_part``: ``{"sports": [...], "exercises": [...]}``, or None when the
    article has no table for it, or the table names no known sport."""
    regions = (method or {}).get("regions")
    table = regions.get(body_part or "") if isinstance(regions, dict) else None
    if not isinstance(table, dict):
        return None
    sports = [s for s in _strings(table.get("sports")) if s in FAMILIES]
    if not sports:
        return None
    return {"sports": sports, "exercises": _strings(table.get("exercises"))}


def resume(method: dict[str, Any] | None, lang: str = "en") -> str | None:
    """``[resume]`` in ``lang`` (English when that is missing), or None."""
    table = (method or {}).get("resume")
    if not isinstance(table, dict):
        return None
    for key in (lang, "en"):
        value = table.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, str) and v.strip()]
