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


# --- step 3: notes and custom articles through the portal ---------------------------------

HEADERS = {"X-VibeSynergy": "portal"}


def _client(runtime):
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    return TestClient(create_portal_app(runtime), base_url="http://localhost")


def test_a_custom_article_is_made_edited_and_archived(wiki) -> None:
    engine = wiki.engine
    made = kb_wiki.create_custom(
        engine,
        "workouts",
        "My   hill drill",
        "Run six hill reps, easy jog down.",
        sources=[{"citation": "Synthetic coach book", "url": "https://example.test/b"}, {}],
        author="user",
    )
    assert made["slug"] == "my-hill-drill" and made["custom"] is True
    assert made["layer"] == "private" and made["supplements"] is None
    assert made["section"] == "workouts" and made["topic"] == "custom-exercise"
    assert [s["citation"] for s in made["sources"]] == ["Synthetic coach book"]
    assert "my-hill-drill" in _slugs(kb_wiki.listing(engine, "workouts"))
    # The same title again gets its own slug; a product-like title is not a product slug.
    again = kb_wiki.create_custom(engine, "workouts", "My hill drill", "Text.", author="user")
    assert again["slug"] == "my-hill-drill-2"
    odd = kb_wiki.create_custom(engine, "articles", "Evidence of things", "Text.", author="user")
    assert odd["slug"] == "my-evidence-of-things"

    edited = kb_wiki.edit_custom(
        engine,
        "my-hill-drill",
        title="My hill drill",
        body_md="Run eight hill reps.",
        sources=[{"citation": "Synthetic coach book", "url": "https://example.test/b"}],
        expected_version=made["version"],
        author="user",
    )
    assert edited["body_md"] == "Run eight hill reps." and edited["version"] == 2
    assert len(edited["sources"]) == 1  # the same source is not added twice
    with pytest.raises(knowledge.KnowledgeError) as stale:
        kb_wiki.edit_custom(
            engine, "my-hill-drill", title="x", body_md="y", expected_version=1, author="user"
        )
    assert stale.value.code == "stale"
    gone = kb_wiki.edit_custom(
        engine,
        "my-hill-drill",
        title="My hill drill",
        body_md="Run eight hill reps.",
        expected_version=2,
        author="user",
        status="archived",
    )
    assert gone["archived"] is True
    assert "my-hill-drill" not in _slugs(kb_wiki.listing(engine, "workouts"))
    with pytest.raises(ValueError):
        kb_wiki.create_custom(engine, "nowhere", "T", "B", author="user")
    with pytest.raises(ValueError):
        kb_wiki.create_custom(engine, "articles", "  ", "B", author="user")


def test_a_shipped_article_has_no_edit_but_takes_notes(wiki) -> None:
    client = _client(wiki)
    with pytest.raises(knowledge.KnowledgeError) as refused:
        kb_wiki.edit_custom(
            wiki.engine,
            "evidence-synthetic",
            title="x",
            body_md="y",
            expected_version=1,
            author="user",
        )
    assert refused.value.code == "shipped_read_only"
    reply = client.post(
        "/api/kb/custom/edit",
        json={"slug": "evidence-synthetic", "expected_version": 1, "title": "x", "body_md": "y"},
        headers=HEADERS,
    )
    assert reply.status_code == 409 and reply.json()["error"] == "shipped_read_only"
    added = client.post(
        "/api/kb/note",
        json={"slug": "evidence-synthetic", "text": "Synthetic portal note."},
        headers=HEADERS,
    ).json()["data"]
    assert added["author"] == "user" and added["change"]
    edited = client.post(
        "/api/kb/note/edit", json={"id": added["id"], "text": "Changed note."}, headers=HEADERS
    ).json()["data"]
    assert edited["text"] == "Changed note."
    article = client.get("/api/kb/article?slug=evidence-synthetic", headers=HEADERS).json()["data"]
    assert [n["text"] for n in article["notes"]] == ["Changed note."]
    removed = client.post("/api/kb/note/remove", json={"id": added["id"]}, headers=HEADERS)
    undo = client.post(
        f"/api/changes/kb_change/{removed.json()['data']['change']}/revert", headers=HEADERS
    )
    assert undo.status_code == 200
    again = client.get("/api/kb/article?slug=evidence-synthetic", headers=HEADERS).json()["data"]
    assert [n["text"] for n in again["notes"]] == ["Changed note."]
    assert (
        client.post(
            "/api/kb/note", json={"slug": "evidence-synthetic", "text": " "}, headers=HEADERS
        ).status_code
        == 400
    )
    assert (
        client.post("/api/kb/note/remove", json={"id": "nope"}, headers=HEADERS).status_code == 404
    )


def test_custom_article_routes(wiki) -> None:
    client = _client(wiki)
    made = client.post(
        "/api/kb/custom",
        json={
            "section": "methods",
            "title": "My easy week",
            "body_md": "Every fourth week is easy.",
            "sources": [{"citation": "Synthetic note", "url": None}],
        },
        headers=HEADERS,
    )
    assert made.status_code == 200
    slug = made.json()["data"]["slug"]
    listed = client.get("/api/kb/list?tab=methods", headers=HEADERS).json()["data"]
    assert slug in [a["slug"] for a in listed["articles"]]
    bad = client.post(
        "/api/kb/custom", json={"section": "x", "title": "T", "body_md": "B"}, headers=HEADERS
    )
    assert bad.status_code == 400
