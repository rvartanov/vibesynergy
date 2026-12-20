"""Notes on knowledge-base articles (#331, wiki step 1); every name and text is made up."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from sqlalchemy import event, select

from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.query import (
    coach_handbook,
    coach_log,
    coach_prompts,
    kb_notes,
    kb_seeds,
    knowledge,
)
from vibesynergy.store.schema import kb_article, kb_change, kb_proposal

SHIPPED = "event-kinds"  # a slug with a seed in docs/kb/seeds.toml
PROMPT = "coach-prompt-morning"  # a shipped prompt: the athlete approves its changes


def _call(runtime, name: str, arguments: dict) -> tuple[dict | str, bool]:
    answer, is_error = ToolBox(runtime, frozenset(COACH_SCOPES)).call(name, arguments)
    return (answer if is_error else json.loads(answer)["data"]), is_error


def _shipped(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug=SHIPPED,
        author="seed:docs/kb",
        title="Event kinds",
        body_md="Say what to do today.",
        topic="methods",
    )


def _own(runtime, slug: str = "example-own-article") -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug=slug,
        author="user",
        title="Own article",
        body_md="Text of the athlete's own article.",
        topic="example",
    )


def test_a_note_is_added_edited_removed_and_its_latest_change_can_be_undone(runtime) -> None:
    engine = runtime.engine
    _shipped(runtime)
    added = kb_notes.add_note(engine, SHIPPED, "Keep it to two lines.", author="user")
    assert added["article"] == SHIPPED and added["author"] == "user"
    edited = kb_notes.edit_note(engine, added["id"], "Keep it to three lines.", author="coach")
    assert edited["text"] == "Keep it to three lines."
    assert edited["author"] == "user"  # the note keeps its first author
    got = knowledge.get_article(engine, SHIPPED)
    assert [n["text"] for n in got["notes"]] == ["Keep it to three lines."]
    assert got["shipped"] is True and "do not override" in got["notes_note"]

    # Each undo advances the version too.
    knowledge.revert_change(engine, edited["change"], author="user")
    assert kb_notes.list_notes(engine, SHIPPED)["notes"][0]["text"] == "Keep it to two lines."
    removed = kb_notes.remove_note(engine, added["id"], author="user")
    assert kb_notes.list_notes(engine, SHIPPED)["notes"] == []
    knowledge.revert_change(engine, removed["change"], author="user")
    assert len(kb_notes.list_notes(engine, SHIPPED)["notes"]) == 1
    with pytest.raises(knowledge.KnowledgeError, match="changed again"):
        knowledge.revert_change(engine, added["change"], author="user")
    entries = knowledge.kb_change_entries(engine, article=SHIPPED)
    assert len(entries) == 3 and {e["kb"]["kind"] for e in entries} == {"note"}


def test_an_undo_is_refused_once_the_note_changed_again(runtime) -> None:
    engine = runtime.engine
    _shipped(runtime)
    note = kb_notes.add_note(engine, SHIPPED, "First wording.", author="user")
    kb_notes.edit_note(engine, note["id"], "Second wording.", author="user")
    with pytest.raises(knowledge.KnowledgeError):
        knowledge.revert_change(engine, note["change"], author="user")
    with pytest.raises(ValueError):
        kb_notes.add_note(engine, SHIPPED, "   ", author="user")
    with pytest.raises(LookupError):
        kb_notes.edit_note(engine, "kbnote_missing", "x", author="user")


def test_a_shipped_article_is_read_only_for_upsert_and_propose_change(runtime) -> None:
    _shipped(runtime)
    message, is_error = _call(
        runtime, "vibesynergy_kb_upsert", {"slug": SHIPPED, "body_md": "My own text."}
    )
    assert is_error and "vibesynergy_kb_note_add" in message
    with pytest.raises(knowledge.KnowledgeError) as caught:
        knowledge.propose_change(
            runtime.engine,
            kind="article",
            target=SHIPPED,
            rationale="Better wording.",
            author="client:coach",
            changes={"body_md": "My own text."},
        )
    assert caught.value.code == "shipped_read_only"
    # a rule or a source of a shipped article is shipped text too
    with pytest.raises(knowledge.KnowledgeError):
        knowledge.propose_change(
            runtime.engine,
            kind="rule",
            target="MORNING-9",
            rationale="New rule.",
            author="client:coach",
            changes={"text": "Do something.", "article_slug": SHIPPED},
        )
    assert knowledge.get_article(runtime.engine, SHIPPED)["body_md"] == "Say what to do today."


def test_the_athletes_own_instructions_keep_their_approval_flow(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug=PROMPT,
        author="seed:docs/kb",
        title="Morning prompt",
        body_md="Advise for today.",
        topic="coach-prompts",
    )
    proposal = knowledge.propose_change(
        runtime.engine,
        kind="article",
        target=PROMPT,
        rationale="Shorter.",
        author="client:coach",
        changes={"body_md": "Advise briefly."},
    )
    assert proposal["status"] == "pending"
    assert (
        knowledge.approve_proposal(runtime.engine, proposal["id"], actor="user")["status"]
        == "approved"
    )


def test_an_article_without_a_seed_stays_writable(runtime) -> None:
    _own(runtime)
    saved, is_error = _call(
        runtime, "vibesynergy_kb_upsert", {"slug": "example-own-article", "body_md": "Newer."}
    )
    assert not is_error and saved["body_md"] == "Newer."


def test_the_note_tools_and_the_coach_context(runtime) -> None:
    _shipped(runtime)
    added, is_error = _call(
        runtime,
        "vibesynergy_kb_note_add",
        {"article": SHIPPED, "text": "This athlete\nprefers short answers."},
    )
    assert not is_error, added
    assert added["article"] == SHIPPED
    listed, _ = _call(runtime, "vibesynergy_kb_notes", {"article": SHIPPED})
    assert [n["id"] for n in listed["notes"]] == [added["id"]]
    got, _ = _call(runtime, "vibesynergy_kb_get", {"slug": SHIPPED})
    assert got["notes"][0]["text"].startswith("This athlete")

    block = kb_notes.context_block(runtime.engine, SHIPPED)
    assert "do not override" in block
    assert block.splitlines()[-1].endswith("This athlete prefers short answers.")
    assert "client:" in block.splitlines()[-1] or "mcp" in block.splitlines()[-1]
    knowledge.upsert_article(
        runtime.engine,
        slug=PROMPT,
        author="seed:docs/kb",
        title="Morning prompt",
        body_md="Advise for today.",
        topic="coach-prompts",
    )
    kb_notes.add_note(runtime.engine, PROMPT, "Keep it short.", author="user")
    assert coach_prompts.prompt(runtime.engine, "morning")["notes_md"].endswith("Keep it short.")
    index = coach_handbook.knowledge_index(runtime.engine)
    entry = next(a for a in index["articles"] if a["slug"] == SHIPPED)
    assert entry["notes"] == block.splitlines()[1:]

    _call(runtime, "vibesynergy_kb_note_remove", {"note_id": added["id"]})
    assert kb_notes.context_block(runtime.engine, SHIPPED) == ""
    entry = next(
        a
        for a in coach_handbook.knowledge_index(runtime.engine)["articles"]
        if a["slug"] == SHIPPED
    )
    assert "notes" not in entry


def test_normalized_shipped_writes_and_old_approval_are_refused(runtime):
    engine = runtime.engine
    _shipped(runtime)
    _own(runtime)
    slug = f" {SHIPPED} "
    for write in (
        lambda: knowledge.upsert_article(engine, slug=slug, author="user", body_md="Edited."),
        lambda: knowledge.edit_article(
            engine, slug, author="user", expected_version=1, title="New"
        ),
        lambda: coach_log.revert(engine, "article", slug, 1, actor="user"),
    ):
        with pytest.raises(knowledge.KnowledgeError, match="read-only"):
            write()
    result, error = _call(runtime, "vibesynergy_kb_upsert", {"slug": slug, "title": "New"})
    assert error and "read-only" in result
    proposal = knowledge.propose_change(
        engine,
        kind="article",
        target="example-own-article",
        changes={"title": "Edited"},
        author="user",
        rationale="Shorter.",
    )
    with engine.begin() as conn:
        conn.execute(
            kb_proposal.update().where(kb_proposal.c.id == proposal["id"]).values(target=SHIPPED)
        )
    with pytest.raises(knowledge.KnowledgeError, match="read-only"):
        knowledge.approve_proposal(engine, proposal["id"], actor="user")
    assert knowledge.get_proposal(engine, proposal["id"])["status"] == "pending"


@pytest.mark.parametrize("kind,target", [("rule", "EX-1"), ("source", "example-source")])
@pytest.mark.parametrize("move_into_shipped", [True, False])
def test_move_checks_both_owners(runtime, kind, target, move_into_shipped):
    engine = runtime.engine
    _own(runtime)
    _own(runtime, "example-other")
    knowledge.upsert_article(
        engine,
        slug="example-own-article",
        author="user",
        rules=[{"id": "EX-1", "text": "Example rule."}],
        sources=[{"id": "example-source", "citation": "Example citation."}],
    )
    proposal = knowledge.propose_change(
        engine,
        kind=kind,
        target=target,
        changes={"article_slug": "example-other"},
        author="user",
        rationale="Move.",
    )
    # Simulate a manifest now shipping one endpoint of an older pending move.
    protected = "example-other" if move_into_shipped else "example-own-article"
    with engine.begin() as conn:
        conn.execute(kb_article.update().where(kb_article.c.slug == protected).values(slug=SHIPPED))
        dest = SHIPPED if move_into_shipped else "example-other"
        conn.execute(
            kb_proposal.update()
            .where(kb_proposal.c.id == proposal["id"])
            .values(changes={"article_slug": dest})
        )
    with pytest.raises(knowledge.KnowledgeError, match="read-only"):
        knowledge.propose_change(
            engine,
            kind=kind,
            target=target,
            changes={"article_slug": dest},
            author="user",
            rationale="Move again.",
        )
    with pytest.raises(knowledge.KnowledgeError, match="read-only"):
        knowledge.approve_proposal(engine, proposal["id"], actor="user")
    if kind == "source" and not move_into_shipped:
        with pytest.raises(knowledge.KnowledgeError, match="read-only"):
            knowledge.upsert_article(
                engine,
                slug=dest,
                author="user",
                sources=[{"id": target, "citation": "Moved citation."}],
            )
    if not move_into_shipped:
        with pytest.raises(knowledge.KnowledgeError, match="read-only"):
            coach_log.revert(engine, kind, target, 1, actor="user")


def test_missing_manifest_protects_seeded_product(runtime, monkeypatch):
    _shipped(runtime)
    with runtime.engine.begin() as conn:
        conn.execute(
            kb_article.update()
            .where(kb_article.c.slug == SHIPPED)
            .values(seed_base={"file": "example.md"})
        )

    def missing():
        raise kb_seeds.SeedError("missing manifest")

    monkeypatch.setattr(kb_seeds, "load", missing)
    assert knowledge.get_article(runtime.engine, SHIPPED)["shipped"]
    with pytest.raises(knowledge.KnowledgeError, match="read-only"):
        knowledge.upsert_article(runtime.engine, slug=SHIPPED, author="user", body_md="Changed.")


def test_matching_text_does_not_reenable_old_undo(runtime):
    _shipped(runtime)
    note = kb_notes.add_note(runtime.engine, SHIPPED, "A", author="user")
    kb_notes.edit_note(runtime.engine, note["id"], "B", author="user")
    latest = kb_notes.edit_note(runtime.engine, note["id"], "A", author="user")
    assert knowledge.kb_change_entry(runtime.engine, latest["change"])["undo"]["available"]
    with pytest.raises(knowledge.KnowledgeError, match="changed again"):
        knowledge.revert_change(runtime.engine, note["change"], author="user")


def test_removed_text_only_in_explicit_change_log(runtime):
    _shipped(runtime)
    marker = "Synthetic copper sundial"
    note = kb_notes.add_note(runtime.engine, SHIPPED, marker, author="user")
    kb_notes.remove_note(runtime.engine, note["id"], author="user")
    assert marker not in json.dumps(knowledge.get_article(runtime.engine, SHIPPED))
    assert marker in json.dumps(knowledge.kb_change_entry(runtime.engine, note["change"]))


@pytest.mark.parametrize("operation", ["edit", "remove", "revert"])
def test_stale_note_update_writes_no_audit(runtime, operation):
    _shipped(runtime)
    engine = runtime.engine
    note = kb_notes.add_note(engine, SHIPPED, "Original.", author="user")

    def advance_version(conn, cursor, statement, parameters, context, many):
        if statement.startswith("UPDATE kb_note SET"):
            cursor.execute("UPDATE kb_note SET version=version+1 WHERE id=?", (note["id"],))

    with engine.connect() as conn:
        before = conn.execute(select(kb_change)).all()
    event.listen(engine, "before_cursor_execute", advance_version)
    try:
        with pytest.raises(knowledge.KnowledgeError, match="changed again"):
            if operation == "edit":
                kb_notes.edit_note(engine, note["id"], "Edit.", author="user")
            elif operation == "remove":
                kb_notes.remove_note(engine, note["id"], author="user")
            else:
                knowledge.revert_change(engine, note["change"], author="user")
    finally:
        event.remove(engine, "before_cursor_execute", advance_version)
    with engine.connect() as conn:
        assert conn.execute(select(kb_change)).all() == before
    assert kb_notes.list_notes(engine, SHIPPED)["notes"][0]["text"] == "Original."


def test_seed_sync_can_update_shipped_article_rule_and_source(runtime, monkeypatch):
    seed = kb_seeds.Seed(
        slug="example-seed",
        file="example.md",
        title="Example",
        topic="methods",
        grade="C",
        body_md="First.",
        rules=({"id": "EX-1", "text": "First rule."},),
        sources=({"id": "example-source", "citation": "First citation."},),
    )
    monkeypatch.setattr(kb_seeds, "load", lambda root=None: [seed])
    assert kb_seeds.sync(runtime.engine)["counts"] == {"created": 1}
    seed = replace(
        seed,
        body_md="Second.",
        rules=({"id": "EX-1", "text": "Second rule."},),
        sources=({"id": "example-source", "citation": "Second citation."},),
    )
    assert kb_seeds.sync(runtime.engine)["counts"] == {"updated": 1}
    view = knowledge.get_article(runtime.engine, seed.slug)
    assert (view["body_md"], view["rules"][0]["text"], view["sources"][0]["citation"]) == (
        "Second.",
        "Second rule.",
        "Second citation.",
    )
    with pytest.raises(knowledge.KnowledgeError, match="read-only"):
        knowledge.upsert_article(
            runtime.engine, slug=seed.slug, author=kb_seeds.SEED_AUTHOR, body_md="Another edit."
        )


def _with_rule(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="example-evidence",
        author="user",
        title="Example evidence",
        body_md="Example text.",
        topic="example",
        rules=[{"id": "EXA-1", "text": "Example rule.", "grade": "B"}],
    )


def test_a_note_can_say_which_rule_it_departs_from_and_undo_restores_it(runtime) -> None:
    engine = runtime.engine
    _shipped(runtime)
    _with_rule(runtime)
    plain = kb_notes.add_note(engine, SHIPPED, "A plain note.", author="user")
    assert plain["departs_from"] == []
    note = kb_notes.add_note(
        engine, SHIPPED, "Skip the warm-up.", author="coach", departs_from=["exa-1", "EXA-1"]
    )
    assert note["departs_from"] == ["EXA-1"]  # the rule's own spelling, once
    assert "marked as departing from EXA-1" in "\n".join(
        kb_notes.context_block(engine, SHIPPED).splitlines()[1:]
    )
    got = knowledge.get_article(engine, SHIPPED)
    assert [n["departs_from"] for n in got["notes"]] == [[], ["EXA-1"]]

    # Text alone keeps the marker; an empty list clears it; an undo brings it back.
    kept = kb_notes.edit_note(engine, note["id"], "Skip the warm-up today.", author="coach")
    assert kept["departs_from"] == ["EXA-1"]
    cleared = kb_notes.edit_note(engine, note["id"], departs_from=[], author="coach")
    assert cleared["departs_from"] == [] and cleared["text"] == "Skip the warm-up today."
    knowledge.revert_change(engine, cleared["change"], author="user")
    assert kb_notes.list_notes(engine, SHIPPED)["notes"][1]["departs_from"] == ["EXA-1"]
    with pytest.raises(ValueError, match="changes nothing"):
        kb_notes.edit_note(engine, note["id"], departs_from=["EXA-1"], author="coach")
    with pytest.raises(ValueError, match="give the new text"):
        kb_notes.edit_note(engine, note["id"], author="coach")


def test_departs_from_only_takes_rules_that_exist(runtime) -> None:
    engine = runtime.engine
    _shipped(runtime)
    with pytest.raises(ValueError, match="no rule NOPE-1"):
        kb_notes.add_note(engine, SHIPPED, "Text.", author="user", departs_from=["NOPE-1"])
    with pytest.raises(ValueError, match="rule id must look like"):
        kb_notes.add_note(engine, SHIPPED, "Text.", author="user", departs_from=["not a rule"])
    with pytest.raises(ValueError, match="list of rule ids"):
        kb_notes.add_note(engine, SHIPPED, "Text.", author="user", departs_from="EXA-1")  # type: ignore[arg-type]
    assert kb_notes.list_notes(engine, SHIPPED)["notes"] == []


def test_the_note_tools_take_departs_from(runtime) -> None:
    _shipped(runtime)
    _with_rule(runtime)
    added, is_error = _call(
        runtime,
        "vibesynergy_kb_note_add",
        {"article": SHIPPED, "text": "Different here.", "departs_from": ["EXA-1"]},
    )
    assert not is_error, added
    assert added["departs_from"] == ["EXA-1"]
    edited, is_error = _call(
        runtime, "vibesynergy_kb_note_edit", {"note_id": added["id"], "departs_from": []}
    )
    assert not is_error, edited
    assert edited["departs_from"] == [] and edited["text"] == "Different here."
    _, is_error = _call(
        runtime, "vibesynergy_kb_note_edit", {"note_id": added["id"], "departs_from": ["NOPE-1"]}
    )
    assert is_error
