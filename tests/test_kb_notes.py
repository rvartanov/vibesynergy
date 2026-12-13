"""Notes on knowledge-base articles (#331, wiki step 1); every name and text is made up."""

from __future__ import annotations

import json

import pytest

from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.query import coach_handbook, coach_prompts, kb_notes, knowledge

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


def test_a_note_is_added_edited_removed_and_every_step_can_be_undone(runtime) -> None:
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

    # undo the edit, then the add; the log has an entry for each
    knowledge.revert_change(engine, edited["change"], author="user")
    assert kb_notes.list_notes(engine, SHIPPED)["notes"][0]["text"] == "Keep it to two lines."
    removed = kb_notes.remove_note(engine, added["id"], author="user")
    assert kb_notes.list_notes(engine, SHIPPED)["notes"] == []
    knowledge.revert_change(engine, removed["change"], author="user")
    assert len(kb_notes.list_notes(engine, SHIPPED)["notes"]) == 1
    knowledge.revert_change(engine, added["change"], author="user")
    assert kb_notes.list_notes(engine)["notes"] == []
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
