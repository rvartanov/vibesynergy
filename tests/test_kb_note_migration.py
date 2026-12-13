"""Migration 0108 turns short private supplements into notes and keeps the rest (#331);
synthetic data only."""

from __future__ import annotations

import json

from alembic import command
from sqlalchemy import text

from vibesynergy.store.db import _alembic_config, create_db_engine, upgrade

AT = "2026-10-01T08:00:00.000000+00:00"
LATER = "2026-10-05T09:30:00.000000+00:00"
SEED_BASE = json.dumps({"file": "x.md", "hash": "abc"})


def _article(conn, ident, slug, body, *, layer="private", supplements=None, status="active"):
    conn.execute(
        text(
            "INSERT INTO kb_article (id, slug, topic, title, body_md, evidence_grade, status,"
            " version, created_at, updated_at, author, layer, supplements, seed_base)"
            " VALUES (:id, :slug, 'example', :title, :body, 'C', :status, 2, :at, :later,"
            " :author, :layer, :supplements, :base)"
        ),
        {
            "id": ident,
            "slug": slug,
            "title": f"Title {slug}",
            "body": body,
            "status": status,
            "at": AT,
            "later": LATER,
            "author": f"author-{slug}",
            "layer": layer,
            "supplements": supplements,
            "base": SEED_BASE if layer == "product" else None,
        },
    )
    for version in (1, 2):
        conn.execute(
            text(
                "INSERT INTO kb_article_revision (article_id, version, slug, topic, title,"
                " body_md, evidence_grade, status, author, created_at, proposal_id)"
                " VALUES (:id, :v, :slug, 'example', :title, :body, 'C', :status, 'a', :at, NULL)"
            ),
            {
                "id": ident,
                "v": version,
                "slug": slug,
                "title": f"T{version}",
                "body": body,
                "status": status,
                "at": AT,
            },
        )


def _dump(conn) -> dict[str, list[tuple]]:
    return {
        table: [tuple(r) for r in conn.execute(text(f"SELECT * FROM {table} ORDER BY 1, 2"))]
        for table in ("kb_article", "kb_article_revision", "kb_rule", "kb_source")
    }


def _fill(engine) -> None:
    with engine.begin() as conn:
        _article(conn, "a-prod", "example-method", "Shipped text.", layer="product")
        _article(conn, "a-short", "own-remark", "Walk the warm-up.", supplements="example-method")
        _article(conn, "a-edge", "own-edge", "x" * 1500, supplements="example-method")
        _article(conn, "a-long", "own-long", "x" * 1501, supplements="example-method")
        _article(
            conn, "a-head", "own-head", "Intro\n\n## Part\nMore.", supplements="example-method"
        )
        _article(conn, "a-hash", "own-hash", "Use # of reps\n#tag", supplements="example-method")
        _article(
            conn, "a-draft", "own-draft", "Short.", supplements="example-method", status="draft"
        )
        _article(conn, "a-alone", "own-alone", "Not attached.", supplements=None)
        _article(conn, "a-gone", "own-gone", "Target missing.", supplements="no-such-article")
        _article(conn, "a-rule", "own-rule", "Has a rule.", supplements="example-method")
        conn.execute(
            text(
                "INSERT INTO kb_rule (id, article_id, text, grade, active, version, created_at,"
                " updated_at) VALUES ('OWN-1', 'a-rule', 'Rule.', 'C', 1, 1, :at, :at)"
            ),
            {"at": AT},
        )
        _article(conn, "a-wait", "own-wait", "A proposal waits.", supplements="example-method")
        conn.execute(
            text(
                "INSERT INTO kb_proposal (id, kind, target, base_version, changes, rationale,"
                " status, author, created_at) VALUES ('p1', 'article', 'own-wait', 2, '{}', 'r',"
                " 'pending', 'a', :at)"
            ),
            {"at": AT},
        )


def test_short_supplements_become_notes_and_the_rest_stays(tmp_path) -> None:
    engine = create_db_engine(tmp_path / "kb.db")
    upgrade(engine, "0107")
    _fill(engine)
    upgrade(engine, "0108")
    with engine.connect() as conn:
        slugs = {r[0] for r in conn.execute(text("SELECT slug FROM kb_article"))}
        notes = conn.execute(
            text("SELECT article_id, text, author, created_at, updated_at, deleted_at FROM kb_note")
        ).all()
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        left = {r[0] for r in conn.execute(text("SELECT article_id FROM kb_article_revision"))}
    assert {s for s in slugs if s.startswith("own-") or s == "example-method"} == {
        "example-method",
        "own-long",
        "own-head",
        "own-draft",
        "own-alone",
        "own-gone",
        "own-rule",
        "own-wait",
    }
    assert "own-remark" not in slugs and "a-short" not in left
    # the short one and the exact limit (1500) and the hash that is no heading: notes
    assert "own-edge" not in slugs and "own-hash" not in slugs
    assert {n[1] for n in notes} == {"Walk the warm-up.", "x" * 1500, "Use # of reps\n#tag"}
    note = next(n for n in notes if n[1] == "Walk the warm-up.")
    assert note == ("a-prod", "Walk the warm-up.", "author-own-remark", AT, LATER, None)
    engine.dispose()


def test_downgrade_puts_every_converted_article_back_exactly(tmp_path) -> None:
    engine = create_db_engine(tmp_path / "kb.db")
    upgrade(engine, "0107")
    _fill(engine)
    with engine.connect() as conn:
        before = _dump(conn)
    upgrade(engine, "0108")
    cfg = _alembic_config()
    with engine.begin() as conn:
        # a note written after the upgrade has no origin: the downgrade drops it with the table
        conn.execute(
            text(
                "INSERT INTO kb_note (id, article_id, text, author, created_at, updated_at)"
                " VALUES ('n-new', 'a-prod', 'New note.', 'u', :at, :at)"
            ),
            {"at": AT},
        )
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0107")
    with engine.connect() as conn:
        assert _dump(conn) == before
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        assert not conn.execute(text("SELECT 1 FROM sqlite_master WHERE name = 'kb_note'")).first()
    # and up again: the same result
    upgrade(engine, "0108")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM kb_note")).scalar() == 3
    engine.dispose()
