"""The knowledge base as a wiki (#331, step 2): sections, lists, search, one article; every
name and text is made up."""

from __future__ import annotations

import pytest

from vibesynergy.query import kb_notes, kb_wiki, knowledge


def _article(runtime, slug: str, topic: str, **extra) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug=slug,
        author="user",
        title=extra.pop("title", f"Title of {slug}"),
        body_md=extra.pop("body_md", f"Text of {slug}."),
        topic=topic,
        **extra,
    )


@pytest.fixture
def wiki(runtime):
    _article(runtime, "method-synthetic", "plan-methods")
    _article(runtime, "workout-method", "workout-method")
    _article(
        runtime,
        "evidence-synthetic",
        "synthetic-topic",
        body_md="Uses SYN-1 and OTHER-2 for the example.",
        rules=[{"id": "SYN-1", "text": "Synthetic rule one.", "grade": "B"}],
        sources=[{"citation": "Synthetic source, 2020.", "url": "https://example.test/s"}],
    )
    _article(
        runtime,
        "evidence-other",
        "other-topic",
        rules=[{"id": "OTHER-2", "text": "Synthetic rule two.", "grade": "C"}],
    )
    _article(runtime, "coach-prompt-morning", "coach-prompts")
    _article(runtime, "evidence-old", "old-topic", status="archived")
    knowledge.upsert_article(
        runtime.engine,
        slug="my-method-note",
        author="user",
        title="My own take",
        body_md="# My own take\nSynthetic custom text.",
        topic="example",
        layer="private",
        supplements="method-synthetic",
    )
    return runtime


def _slugs(listing) -> list[str]:
    return [item["slug"] for item in listing["articles"]]


def test_articles_sit_in_their_section(wiki) -> None:
    engine = wiki.engine
    methods = kb_wiki.listing(engine, "methods")
    assert {"method-synthetic", "my-method-note"} <= set(_slugs(methods))
    custom = next(i for i in methods["articles"] if i["slug"] == "my-method-note")
    assert custom["custom"] is True and custom["supplements"] == "method-synthetic"
    assert "workout-method" in _slugs(kb_wiki.listing(engine, "workouts"))
    articles = kb_wiki.listing(engine, "articles")
    assert {"evidence-synthetic", "evidence-other"} <= set(_slugs(articles))
    assert "method-synthetic" not in _slugs(articles)
    # The AI coach's own instructions are not part of these tabs.
    assert kb_wiki.article(engine, "coach-prompt-morning")["section"] == "coach"
    with pytest.raises(ValueError):
        kb_wiki.listing(engine, "coach")


def test_archived_articles_only_when_asked(wiki) -> None:
    engine = wiki.engine
    shown = kb_wiki.listing(engine, "articles")
    assert "evidence-old" not in _slugs(shown) and shown["archived_count"] == 1
    old = kb_wiki.listing(engine, "articles", archived=True)
    assert "evidence-old" in _slugs(old) and "evidence-synthetic" not in _slugs(old)
    assert old["articles"][0]["status"] != "active"


def test_notes_are_counted_and_shown_with_the_article(wiki) -> None:
    engine = wiki.engine
    kb_notes.add_note(engine, "evidence-synthetic", "Synthetic note.", author="user")
    item = next(
        i
        for i in kb_wiki.listing(engine, "articles")["articles"]
        if i["slug"] == "evidence-synthetic"
    )
    assert item["notes"] == 1 and item["rules"] == 1 and item["sources"] == 1
    view = kb_wiki.article(engine, "evidence-synthetic")
    assert view["section"] == "articles" and view["custom"] is False
    assert [n["text"] for n in view["notes"]] == ["Synthetic note."]
    assert view["cited_rules"] == [{"id": "OTHER-2", "article": "evidence-other"}]
    assert view["history"][0]["version"] == 1


def test_rules_sources_and_search(wiki) -> None:
    engine = wiki.engine
    rules = kb_wiki.rules_listing(engine)["rules"]
    syn = next(r for r in rules if r["id"] == "SYN-1")
    ids = [r["id"] for r in rules]
    assert ids.index("OTHER-2") < ids.index("SYN-1")
    assert syn["article"] == "evidence-synthetic" and syn["section"] == "articles"
    sources = kb_wiki.sources_listing(engine)["sources"]
    assert "Synthetic source, 2020." in [s["citation"] for s in sources]
    found = kb_wiki.search(engine, "synthetic")["hits"]
    assert {h["article_slug"] for h in found} >= {"evidence-synthetic", "my-method-note"}
    assert all(h["article_slug"] != "evidence-old" for h in found)
    assert next(h for h in found if h["article_slug"] == "my-method-note")["custom"] is True
    with pytest.raises(ValueError):
        kb_wiki.search(engine, "   ")


def test_changes_hold_note_changes_too(wiki) -> None:
    kb_notes.add_note(wiki.engine, "evidence-synthetic", "Synthetic note.", author="user")
    changes = kb_wiki.changes(wiki.engine)
    assert changes["changes"][0]["kb"]["kind"] == "note"
    assert changes["changes"][0]["link"] == "#/kb/article/evidence-synthetic"
    assert set(changes) == {"proposals", "changes", "warnings", "editorial"}
