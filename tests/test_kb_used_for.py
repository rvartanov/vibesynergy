"""Every shipped knowledge-base article says what it is used for (#467).

The text lives in ``docs/kb/seeds.toml`` (``used_for``). An article that a code file reads
names that file in ``read_by``; the check fails when the file no longer holds the slug (or
``read_marker``), so the statement cannot go stale. The field is not part of what the sync
compares, so it never makes a conflict on an install that edited the article.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vibesynergy.query import kb_seeds, knowledge

PACKAGE = Path(kb_seeds.__file__).resolve().parents[1]
SEEDS = kb_seeds.load()


def test_every_seed_says_what_it_is_used_for() -> None:
    missing = [s.slug for s in SEEDS if len(s.used_for) < 20]
    assert not missing, f"no used_for in docs/kb/seeds.toml for: {missing}"


@pytest.mark.parametrize("seed", [s for s in SEEDS if s.read_by], ids=lambda s: s.slug)
def test_a_named_reader_still_reads_the_article(seed: kb_seeds.Seed) -> None:
    needle = seed.read_marker or seed.slug
    for rel in seed.read_by:
        path = PACKAGE / rel
        assert path.is_file(), f"{seed.slug}: read_by names {rel}, which does not exist"
        assert needle in path.read_text(encoding="utf-8"), (
            f"{seed.slug}: {rel} no longer holds {needle!r}; update read_by or used_for"
        )


def test_the_field_is_not_part_of_what_the_sync_compares() -> None:
    seed = SEEDS[0]
    base = kb_seeds.content_hash(seed.content())
    changed = kb_seeds.Seed(
        **{**seed.__dict__, "used_for": "Something else entirely, written later."}
    )
    assert kb_seeds.content_hash(changed.content()) == base
    assert "used_for" not in seed.content()


def test_the_article_view_carries_it_for_a_shipped_article_only(runtime) -> None:
    engine = runtime.engine
    knowledge.upsert_article(
        engine, slug="event-kinds", title="T", body_md="Text.", topic="season-method", author="user"
    )
    knowledge.upsert_article(
        engine, slug="my-own-note", title="T2", body_md="Text.", topic="mine", author="user"
    )
    assert knowledge.get_article(engine, "event-kinds")["used_for"] == kb_seeds.used_for(
        "event-kinds"
    )
    assert knowledge.get_article(engine, "event-kinds")["used_for"]
    assert knowledge.get_article(engine, "my-own-note")["used_for"] == ""
