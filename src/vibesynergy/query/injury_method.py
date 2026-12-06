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

Part two (#328), all optional; without them the outcome is the strict one of part one and
the advice names the missing rule (the labelled fallback):

- ``[regions.<body_part>.spare.<sport>]``: a session of a resting sport that spares the
  region (leg-only swimming for a shoulder) stays possible. ``words``: what a session's
  title or description says when it is such a session ("kick", "legs only"); ``en`` and
  ``nl``: how the advice names it.
- ``[regions.<body_part>] leave_out``: the exercises to leave out as the workout method's
  Garmin exercise codes (``SHOULDER_PRESS``, ``PUSH_UP``; the same names as Limits, #332).
- ``[regions.<body_part>.rehab]``: ``en`` and ``nl``, rehab and mobility work that fits;
  the general ``[rehab]`` when a region has none.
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
    out: dict[str, Any] = {"sports": sports, "exercises": _strings(table.get("exercises"))}
    spare = _spare(table.get("spare"), sports)
    if spare:
        out["spare"] = spare
    codes = [c for c in _strings(table.get("leave_out")) if _CODE.fullmatch(c)]
    if codes:
        out["leave_out"] = codes
    rehab = _texts(table.get("rehab")) or _texts((method or {}).get("rehab"))
    if rehab:
        out["rehab"] = rehab
    return out


# A Garmin exercise code or category of the workout method: ``SQUAT``, ``SQUAT/GOBLET_SQUAT``.
_CODE = re.compile(r"[A-Z][A-Z0-9_]*(/[A-Z][A-Z0-9_]*)?")


def _texts(value: Any) -> dict[str, str]:
    """``{"en": …, "nl": …}`` from a table, only the non-empty strings."""
    if not isinstance(value, dict):
        return {}
    return {
        lang: text.strip()
        for lang in ("en", "nl")
        if isinstance(text := value.get(lang), str) and text.strip()
    }


def _spare(value: Any, sports: list[str]) -> dict[str, dict[str, Any]]:
    """Per resting sport, the session that spares the region: ``words`` that show it (lower
    case) and its name per language. A sport without words is left out: no session can be
    recognised as sparing, so the sport rests."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for sport, table in value.items():
        if sport not in sports or not isinstance(table, dict):
            continue
        words = [w.casefold() for w in _strings(table.get("words"))]
        if words:
            out[sport] = {"words": words, **_texts(table)}
    return out


def sparing_text(title: str | None, description: str | None) -> str:
    """What may show that a session spares a region: its title only. Not the description: a
    drill in the warm-up ("4x50 kick") does not make a whole swim spare the shoulder, and a
    complaint's cue line names every sport's sparing session at once."""
    del description
    return str(title or "")


# A title with a negation never counts as sparing (#328 review): "no kick", "No pull buoy
# today", "geen beenslag", "not legs only". Whole words, English and Dutch.
NEGATIONS = frozenset({"no", "not", "without", "never", "skip", "geen", "niet", "zonder", "nooit"})


def session_spares(row: dict[str, Any] | None) -> list[str] | None:
    """The structured ``spares`` field of a planned session: the body parts it spares, set by
    whoever wrote it. ``None`` when the session has none (then its title is read)."""
    row = row or {}
    found = row.get("spares")
    if found is None and isinstance(row.get("extra"), dict):
        found = row["extra"].get("spares")
    if found is None:
        return None
    if isinstance(found, str):
        found = [found]
    return [str(p).strip().lower() for p in found if str(p).strip()]


def spares(
    spare: dict[str, Any] | None, text: str | None, structured: list[str] | None = None
) -> bool:
    """Whether a session spares a region. The session's structured ``spares`` list (body
    parts) wins when present: it must name the region's part (``spare["part"]``). Else its
    title must name a sparing session from the knowledge base as whole words ("kick" is not
    in "Kick-off"), and a title with a negation ("no kick", "geen beenslag") never counts."""
    spare = spare or {}
    if structured is not None:
        return bool(spare.get("part")) and spare["part"] in structured
    folded = (text or "").casefold()
    if not folded or NEGATIONS & set(re.findall(r"[^\W_]+", folded)):
        return False
    words = spare.get("words") or []
    return any(
        re.search(rf"(?<![\w-]){re.escape(str(w).casefold())}(?![\w-])", folded) for w in words
    )


def lint(method: dict[str, Any] | None) -> list[str]:
    """What is wrong with the article's tables, as lines for the KB check (#328): unknown
    body parts, sports outside the families, a spare table for a sport that does not rest,
    codes that are not exercise codes, a ``max_pain`` outside 0-10."""
    from vibesynergy.query.journal import BODY_PARTS

    problems: list[str] = []
    method = method or {}
    scoped = method.get("scoped")
    if isinstance(scoped, dict) and "max_pain" in scoped and max_pain(method) is None:
        problems.append("[scoped] max_pain is not a score from 0 to 10")
    regions = method.get("regions")
    if regions is not None and not isinstance(regions, dict):
        return [*problems, "[regions] is not a table"]
    for part, table in (regions or {}).items():
        where = f"[regions.{part}]"
        if part not in BODY_PARTS:
            problems.append(f"{where}: unknown body part")
        if not isinstance(table, dict):
            problems.append(f"{where}: not a table")
            continue
        sports = _strings(table.get("sports"))
        for sport in sports:
            if sport not in FAMILIES:
                problems.append(f"{where}: sport {sport!r} is not one of {', '.join(FAMILIES)}")
        if not sports:
            problems.append(f"{where}: no sports")
        for code in _strings(table.get("leave_out")):
            if not _CODE.fullmatch(code):
                problems.append(f"{where}: leave_out {code!r} is not an exercise code")
        spare = table.get("spare")
        for sport, entry in spare.items() if isinstance(spare, dict) else []:
            if sport not in sports:
                problems.append(f"{where}.spare.{sport}: the sport does not rest for this region")
            if not isinstance(entry, dict) or not _strings(entry.get("words")):
                problems.append(f"{where}.spare.{sport}: no words")
    return problems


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
