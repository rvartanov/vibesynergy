"""The knowledge base as a wiki the athlete browses (#331, steps 2 and 3).

Shipped articles are read-only; the athlete steers them with notes (``kb_notes``) and adds
custom articles of their own (layer ``private``). This module is what the portal's Knowledge
base section reads and writes: the articles by section (methods, workouts, articles), the
rules, the sources, one search over all of it, an article with its notes, and the custom
articles.

An article belongs to one section. The AI coach's own instructions (routine prompts,
profiles, the coach loop) are the ``coach`` section: the portal shows them under Coach, not
here. A custom article's section is stored in its topic (``custom-method``,
``custom-exercise``, ``custom-article``, ``custom-workout`` for the own workouts of Training →
Workouts); a private article that supplements a shipped one
sits in that one's section.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine

from vibesynergy.query import kb_language, kb_notes, kb_seeds, knowledge
from vibesynergy.store.schema import kb_article, kb_note, kb_rule, kb_source

METHODS = "methods"
WORKOUTS = "workouts"
ARTICLES = "articles"
COACH = "coach"
TABS = (METHODS, WORKOUTS, ARTICLES)
# The AI coach's own instructions: Coach → Coach prompts, not the knowledge base section.
COACH_TOPICS = frozenset({"coach-prompts", "coach-loop", "coach-profile", "intervals-icu"})
# What a custom article's topic says about its section.
CUSTOM_TOPICS = {
    METHODS: "custom-method",
    WORKOUTS: "custom-exercise",
    ARTICLES: "custom-article",
}
# An own workout (#443) is a private article of the Workouts section that Training → Workouts
# lists; the Knowledge base's Workouts tab keeps the method and the exercises.
OWN_WORKOUT_TOPIC = "custom-workout"
_CUSTOM_SECTION = {
    **{topic: section for section, topic in CUSTOM_TOPICS.items()},
    OWN_WORKOUT_TOPIC: WORKOUTS,
}
WORKOUT_TOPICS = frozenset({"workout-method", "exercises"})
METHOD_TOPICS = frozenset({"plan-methods", "season-method"})
TITLE_MAX = 200
BODY_MAX = 50_000
SOURCES_MAX = 20
_NON_SLUG = re.compile(r"[^a-z0-9]+")
_RULE_REF = re.compile(r"\b[A-Za-z][A-Za-z0-9]*-\d+\b")


def _section(row: Mapping[Any, Any], by_slug: Mapping[str, Mapping[Any, Any]]) -> str:
    topic, slug = row["topic"], row["slug"]
    if topic in COACH_TOPICS:
        return COACH
    if topic in _CUSTOM_SECTION:
        return _CUSTOM_SECTION[topic]
    if row["layer"] == kb_seeds.PRIVATE and row["supplements"]:
        base = by_slug.get(row["supplements"])
        if base is not None and base["slug"] != slug:
            return _section(base, {**by_slug, slug: {**row, "supplements": None}})
    if topic in WORKOUT_TOPICS or slug.startswith("swim-technique"):
        return WORKOUTS
    if topic in METHOD_TOPICS or slug.startswith("method-") or slug.endswith("-method"):
        return METHODS
    return ARTICLES


def _articles(conn: Connection) -> dict[str, Mapping[Any, Any]]:
    return {
        row["slug"]: row
        for row in conn.execute(select(kb_article).order_by(kb_article.c.title)).mappings()
    }


def _counts(conn: Connection, table, column) -> dict[str, int]:
    return {
        key: int(total)
        for key, total in conn.execute(
            select(column, func.count()).select_from(table).group_by(column)
        )
    }


def _used_for(row: Mapping[Any, Any]) -> str:
    """What a shipped article is used for; a custom one's first line of text."""
    if knowledge.is_product(row["layer"]):
        return kb_seeds.used_for(row["slug"])
    for line in str(row["body_md"] or "").splitlines():
        line = line.strip().lstrip("#>*- ").strip()
        if line:
            return line[:200]
    return ""


def _item(
    row: Mapping[Any, Any],
    section: str,
    notes: Mapping[str, int],
    rules: Mapping[str, int],
    sources: Mapping[str, int],
    language: str | None = None,
) -> dict[str, Any]:
    return {
        "slug": row["slug"],
        "title": kb_language.title(row["body_md"], language, row["title"]),
        "topic": row["topic"],
        "section": section,
        "status": row["status"],
        "evidence_grade": row["evidence_grade"],
        "custom": row["layer"] == kb_seeds.PRIVATE,
        "supplements": row["supplements"],
        "used_for": _used_for(row),
        "notes": notes.get(row["id"], 0),
        "rules": rules.get(row["id"], 0),
        "sources": sources.get(row["id"], 0),
        "updated_at": knowledge._iso(row["updated_at"]),
    }


def listing(
    engine: Engine, tab: str, *, archived: bool = False, language: str | None = None
) -> dict[str, Any]:
    """The articles of one tab. Archived and draft articles stay out unless ``archived``
    (then only those are listed, read-only); ``archived_count`` is how many there are."""
    if tab not in TABS:
        raise ValueError(f"tab must be one of {', '.join(TABS)}")
    with engine.connect() as conn:
        by_slug = _articles(conn)
        live_notes = {
            key: int(total)
            for key, total in conn.execute(
                select(kb_note.c.article_id, func.count())
                .where(kb_note.c.deleted_at.is_(None))
                .group_by(kb_note.c.article_id)
            )
        }
        rules = _counts(conn, kb_rule, kb_rule.c.article_id)
        sources = _counts(conn, kb_source, kb_source.c.article_id)
    items = []
    away = 0
    for row in by_slug.values():
        if _section(row, by_slug) != tab or row["topic"] == OWN_WORKOUT_TOPIC:
            continue
        if knowledge.in_use(row["status"]) != archived:
            items.append(_item(row, tab, live_notes, rules, sources, language))
        elif not archived:
            away += 1
    if archived:
        away = len(items)
    return {"tab": tab, "archived": archived, "articles": items, "archived_count": away}


def rules_listing(engine: Engine) -> dict[str, Any]:
    """Every active rule of an article in use, by id, with the article it belongs to."""
    with engine.connect() as conn:
        by_slug = _articles(conn)
        rows = (
            conn.execute(
                select(kb_rule, kb_article.c.slug)
                .join(kb_article, kb_article.c.id == kb_rule.c.article_id)
                .where(kb_rule.c.active.is_(True), kb_article.c.status == knowledge.ACTIVE)
                .order_by(kb_rule.c.id)
            )
            .mappings()
            .all()
        )
    out = []
    for row in rows:
        article = by_slug[row["slug"]]
        out.append(
            {
                "id": row["id"],
                "text": row["text"],
                "grade": row["grade"],
                "article": article["slug"],
                "article_title": article["title"],
                "section": _section(article, by_slug),
                "custom": article["layer"] == kb_seeds.PRIVATE,
            }
        )
    return {"rules": out}


def sources_listing(engine: Engine) -> dict[str, Any]:
    """Every source of an article in use, with the article that cites it."""
    with engine.connect() as conn:
        by_slug = _articles(conn)
        rows = (
            conn.execute(
                select(kb_source, kb_article.c.slug)
                .join(kb_article, kb_article.c.id == kb_source.c.article_id)
                .where(kb_article.c.status == knowledge.ACTIVE)
                .order_by(kb_source.c.citation)
            )
            .mappings()
            .all()
        )
    out = []
    for row in rows:
        article = by_slug[row["slug"]]
        out.append(
            {
                "id": row["id"],
                "citation": row["citation"],
                "url": row["url"],
                "doi": row["doi"],
                "article": article["slug"],
                "article_title": article["title"],
                "section": _section(article, by_slug),
            }
        )
    return {"sources": out}


def search(engine: Engine, query: str) -> dict[str, Any]:
    """One search over the whole knowledge base (the existing index: articles, rules and
    sources in use). Each hit names the article it is in and that article's section."""
    hits = knowledge.search(engine, query, limit=50)
    with engine.connect() as conn:
        by_slug = _articles(conn)
    out = []
    for hit in hits:
        article = by_slug.get(hit["article_slug"])
        if article is None:
            continue
        out.append(
            {
                **hit,
                "article_title": article["title"],
                "section": _section(article, by_slug),
                "custom": article["layer"] == kb_seeds.PRIVATE,
            }
        )
    return {"query": " ".join(query.split()), "hits": out}


def article(engine: Engine, slug: str, language: str | None = None) -> dict[str, Any]:
    """One article for the portal: its text, rules, sources, notes and versions, with its
    section, whether it is the athlete's own (editable) and the rules its text cites."""
    view = knowledge.get_article(engine, slug, language=language)
    with engine.connect() as conn:
        by_slug = _articles(conn)
        row = by_slug[view["slug"]]
        cited_ids = {m.upper() for m in _RULE_REF.findall(view["body_md"] or "")}
        own = {rule["id"].upper() for rule in view["rules"]}
        cited = []
        if cited_ids - own:
            for rule, owner in conn.execute(
                select(kb_rule.c.id, kb_article.c.slug)
                .join(kb_article, kb_article.c.id == kb_rule.c.article_id)
                .where(kb_rule.c.active.is_(True), kb_article.c.status == knowledge.ACTIVE)
                .order_by(kb_rule.c.id)
            ):
                if rule.upper() in cited_ids - own:
                    cited.append({"id": rule, "article": owner})
        view["section"] = _section(row, by_slug)
        view["custom"] = row["layer"] == kb_seeds.PRIVATE
        view["archived"] = not knowledge.in_use(row["status"])
        view["cited_rules"] = cited
        base = by_slug.get(row["supplements"]) if row["supplements"] else None
        view["supplements_article"] = (
            {"slug": base["slug"], "title": base["title"]} if base is not None else None
        )
        view["notes_label"] = kb_notes.LABEL
    return view


def changes(engine: Engine, *, markers: tuple[str, ...] = ()) -> dict[str, Any]:
    """Changes waiting for a decision, the changes applied without asking (with undo and
    comments, note changes too) and the knowledge base's lint."""
    return {
        "proposals": knowledge.pending_proposals(engine),
        "changes": knowledge.kb_change_entries(engine, days=knowledge.CHANGE_DAYS, limit=50),
        "warnings": knowledge.lint(engine, markers=markers),
        "editorial": knowledge.editorial_changes(engine),
    }


# --- custom articles (step 3) ------------------------------------------------------------


def _slug_for(conn: Connection, title: str) -> str:
    base = _NON_SLUG.sub("-", title.lower()).strip("-")[:60].strip("-") or "article"
    reserved = kb_seeds.product_slugs()
    if base in reserved or base.startswith(kb_seeds.PRODUCT_PREFIXES) or base.endswith("-plan"):
        base = f"my-{base}"
    taken = set(conn.execute(select(kb_article.c.slug)).scalars())
    slug, count = base, 1
    while slug in taken:
        count += 1
        slug = f"{base}-{count}"
    return slug


def _sources(sources: list[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    cleaned = []
    for item in sources or []:
        citation = " ".join(str(item.get("citation") or "").split())
        url = str(item.get("url") or "").strip()
        if not citation and not url:
            continue
        cleaned.append({"citation": citation or url, "url": url or None})
    if len(cleaned) > SOURCES_MAX:
        raise ValueError(f"at most {SOURCES_MAX} sources")
    return cleaned


def create_custom(
    engine: Engine,
    section: str,
    title: str,
    body_md: str,
    *,
    sources: list[Mapping[str, Any]] | None = None,
    author: str,
    supplements: str | None = None,
) -> dict[str, Any]:
    """Add the athlete's own article to a section: it is the ``private`` layer, "custom" in
    the portal, editable, and the AI coach uses it like a shipped one. Returns the article."""
    if section not in TABS:
        raise ValueError(f"section must be one of {', '.join(TABS)}")
    title = " ".join((title or "").split())
    if not title:
        raise ValueError("a custom article needs a title")
    if len(title) > TITLE_MAX:
        raise ValueError(f"the title is at most {TITLE_MAX} characters")
    body = (body_md or "").strip()
    if not body:
        raise ValueError("a custom article needs text")
    if len(body) > BODY_MAX:
        raise ValueError(f"the text is at most {BODY_MAX} characters")
    clean = _sources(sources)
    with engine.connect() as conn:
        slug = _slug_for(conn, title)
    knowledge.upsert_article(
        engine,
        slug=slug,
        author=knowledge._author(author),
        title=title,
        body_md=body,
        topic=CUSTOM_TOPICS[section],
        evidence_grade="D",
        status=knowledge.ACTIVE,
        sources=clean,
        layer=kb_seeds.PRIVATE,
        supplements=supplements,
    )
    return article(engine, slug)


def edit_custom(
    engine: Engine,
    slug: str,
    *,
    title: str,
    body_md: str,
    sources: list[Mapping[str, Any]] | None = None,
    expected_version: int,
    author: str,
    status: str | None = None,
) -> dict[str, Any]:
    """Save the athlete's own article: new title and text (a new version, the change log
    keeps the old one), its sources as given, and optionally archive or bring it back. A
    shipped article is refused."""
    slug = knowledge._slug(slug)
    with engine.connect() as conn:
        row = knowledge._one(conn, kb_article, kb_article.c.slug == slug)
        if row is None:
            raise LookupError(f"no article {slug}")
        if row["layer"] != kb_seeds.PRIVATE:
            raise knowledge.KnowledgeError(
                f"{slug} is a shipped article and is read-only. Add a note to it instead.",
                code="shipped_read_only",
            )
        if int(row["version"]) != int(expected_version):
            raise knowledge.KnowledgeError("the article changed since you opened it", code="stale")
        article_id = row["id"]
        kept = {
            source["id"]: source
            for source in conn.execute(
                select(kb_source).where(kb_source.c.article_id == article_id)
            ).mappings()
        }
    title = " ".join((title or "").split())
    if not title or len(title) > TITLE_MAX:
        raise ValueError("a custom article needs a title of at most 200 characters")
    body = (body_md or "").strip()
    if not body or len(body) > BODY_MAX:
        raise ValueError("a custom article needs text of at most 50000 characters")
    wanted = _sources(sources)
    have = {(s["citation"], s["url"]) for s in kept.values()}
    fresh = [s for s in wanted if (s["citation"], s["url"]) not in have]
    knowledge.upsert_article(
        engine,
        slug=slug,
        author=knowledge._author(author),
        title=title,
        body_md=body,
        status=status,
        sources=fresh,
    )
    return article(engine, slug)
