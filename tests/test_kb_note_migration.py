"""Migration 0108 turns short private supplements into notes and keeps the rest (#331);
synthetic data only."""

from __future__ import annotations

import json

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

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


def test_revision_owners_and_pending_move_destinations_stay_articles(tmp_path):
    engine = create_db_engine(tmp_path / "kb.db")
    upgrade(engine, "0107")
    _fill(engine)
    with engine.begin() as conn:
        for ident in ("rule-history", "source-history", "rule-destination", "source-destination"):
            _article(conn, ident, ident, "Short.", supplements="example-method")
        conn.exec_driver_sql(
            "INSERT INTO kb_rule_revision (rule_id, version, article_id, text, grade, active,"
            " author, created_at) VALUES ('OWN-1', 1, 'rule-history', 'Rule.', 'C', 1, 'a', ?)",
            (AT,),
        )
        conn.exec_driver_sql(
            "INSERT INTO kb_source (id, article_id, citation, version, created_at, updated_at)"
            " VALUES ('s1', 'a-prod', 'Example.', 2, ?, ?)",
            (AT, AT),
        )
        conn.exec_driver_sql(
            "INSERT INTO kb_source_revision (source_id, version, article_id, citation, author,"
            " created_at) VALUES ('s1', 1, 'source-history', 'Example.', 'a', ?)",
            (AT,),
        )
        for kind, target in (("rule", "OWN-1"), ("source", "s1")):
            conn.exec_driver_sql(
                "INSERT INTO kb_proposal (id, kind, target, base_version, changes, rationale,"
                " status, author, created_at) VALUES (?, ?, ?, 1, ?, 'Move.', 'pending', 'a', ?)",
                (kind, kind, target, json.dumps({"article_slug": kind + "-destination"}), AT),
            )
    upgrade(engine, "0108")
    with engine.connect() as conn:
        assert set(conn.exec_driver_sql("SELECT id FROM kb_article").scalars()) >= {
            "rule-history",
            "source-history",
            "rule-destination",
            "source-destination",
        }


def test_unrelated_existing_fk_violation_survives_round_trip(tmp_path):
    engine = create_db_engine(tmp_path / "kb.db")
    upgrade(engine, "0107")
    _fill(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("DELETE FROM kb_article WHERE id = 'a-alone'")
        before = conn.exec_driver_sql("PRAGMA foreign_key_check").all()
        assert before
    upgrade(engine, "0108")
    with engine.begin() as conn:
        cfg = _alembic_config()
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0107")
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == before


def test_failed_upgrade_rolls_back_table_and_retries(tmp_path):
    engine = create_db_engine(tmp_path / "kb.db")
    upgrade(engine, "0107")
    _fill(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TRIGGER fail_delete BEFORE DELETE ON kb_article WHEN OLD.id = 'a-short'"
            " BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
        )
        before = _dump(conn)
    with pytest.raises(IntegrityError, match="injected failure"):
        upgrade(engine, "0108")
    with engine.begin() as conn:
        assert _dump(conn) == before
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "0107"
        assert not conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='kb_note'").first()
        conn.exec_driver_sql("DROP TRIGGER fail_delete")
    upgrade(engine, "0108")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM kb_note").scalar() == 3


def test_migrated_slug_reserved_until_downgrade(tmp_path):
    engine = create_db_engine(tmp_path / "kb.db")
    upgrade(engine, "0107")
    _fill(engine)
    upgrade(engine, "0108")
    with engine.begin() as conn:
        with pytest.raises(IntegrityError, match="reserved"):
            _article(conn, "new", "own-remark", "New text.")
        _article(conn, "new", "new-remark", "New text.")
        with pytest.raises(IntegrityError, match="reserved"):
            conn.exec_driver_sql("UPDATE kb_article SET slug='own-remark' WHERE id='new'")
        cfg = _alembic_config()
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0107")
        assert conn.exec_driver_sql(
            "SELECT id, slug FROM kb_article WHERE id IN ('new', 'a-short') ORDER BY id"
        ).all() == [("a-short", "own-remark"), ("new", "new-remark")]


def test_departs_from_is_added_and_dropped_by_0111(tmp_path):
    engine = create_db_engine(tmp_path / "kb.db")
    upgrade(engine, "0110")
    with engine.begin() as conn:
        assert "departs_from" not in {
            r[1] for r in conn.exec_driver_sql('PRAGMA table_info("kb_note")')
        }
        _article(conn, "p", "method-x", "Product text.", layer="product")
        conn.exec_driver_sql(
            "INSERT INTO kb_note (id, article_id, text, author, created_at, updated_at)"
            " VALUES ('n1', 'p', 'Existing note.', 'user', :at, :at)",
            {"at": AT},
        )
    upgrade(engine, "0111")
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT departs_from FROM kb_note").all() == [(None,)]
        conn.exec_driver_sql("UPDATE kb_note SET departs_from = :v", {"v": json.dumps(["HRV-2"])})
        cfg = _alembic_config()
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0110")
        assert "departs_from" not in {
            r[1] for r in conn.exec_driver_sql('PRAGMA table_info("kb_note")')
        }
        assert conn.exec_driver_sql("SELECT text FROM kb_note").all() == [("Existing note.",)]
