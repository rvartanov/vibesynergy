"""Migration 0109: media visibility, the opaque ``med_`` alias and the transfer table (#624).
Synthetic data only."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from vibesynergy.store.db import _alembic_config, create_db_engine, upgrade

AT = "2026-10-01T08:00:00.000000+00:00"
IDS = ["med_01AAAAAAAAAAAAAAAAAAAAAAAA", "med_01BBBBBBBBBBBBBBBBBBBBBBBB", "legacy-id-3"]


def _load():
    path = (
        Path(__file__).parents[1]
        / "src/vibesynergy/store/migrations/versions/0109_media_visibility.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0109", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fill(engine) -> None:
    with engine.begin() as conn:
        for n, ident in enumerate(IDS):
            conn.execute(
                text(
                    "INSERT INTO media_item (id, group_id, sha256, content_type, size, width,"
                    " height, phash, display_sha256, thumb_sha256, caption, source, added_at,"
                    " removed_at, kind) VALUES (:id, 'strava:1', :sha, 'image/jpeg', 10, 4, 3,"
                    " '0000000000000000', 'd', 't', :caption, 'vs', :at, :removed, 'photo')"
                ),
                {
                    "id": ident,
                    "sha": f"{n:064x}",
                    "caption": f"caption {n}",
                    "at": AT,
                    "removed": AT if n == 2 else None,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO media_change (group_id, media_id, action, source, author, at)"
                    " VALUES ('strava:1', :id, 'added', 'vs', 'portal', :at)"
                ),
                {"id": ident, "at": AT},
            )


def _items(conn) -> list[tuple]:
    return [
        tuple(r)
        for r in conn.execute(
            text(
                "SELECT id, group_id, sha256, caption, source, added_at, removed_at"
                " FROM media_item ORDER BY id"
            )
        )
    ]


def test_upgrade_backfills_every_row_and_keeps_what_links_showed(tmp_path) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    upgrade(engine, "0108")
    _fill(engine)
    with engine.connect() as conn:
        before = _items(conn)
    upgrade(engine, "0109")
    with engine.connect() as conn:
        assert _items(conn) == before  # nothing else changed, hidden rows included
        rows = conn.execute(text("SELECT id, public_id, visibility FROM media_item")).all()
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        assert conn.execute(text("SELECT count(*) FROM media_change")).scalar() == 3
        assert conn.execute(text("SELECT detail FROM media_change")).scalars().all() == [None] * 3
    module = _load()
    assert {r[0] for r in rows} == set(IDS)
    for ident, alias, visibility in rows:
        assert alias == module.public_id_for(ident)
        assert re.fullmatch(r"med_[0-9a-f]{32}", alias)
        assert visibility == "share"  # what a share link showed until now still shows
    assert len({r[1] for r in rows}) == 3
    engine.dispose()


def _run_upgrade_function(engine) -> None:
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    module = _load()
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        module.upgrade()


def test_the_alias_is_deterministic_and_the_backfill_idempotent(tmp_path) -> None:
    module = _load()
    assert module.public_id_for("x") == module.public_id_for("x") != module.public_id_for("y")
    first = create_db_engine(tmp_path / "a.db")
    upgrade(first, "0108")
    _fill(first)
    upgrade(first, "0109")
    query = "SELECT id, public_id FROM media_item ORDER BY id"
    with first.connect() as conn:
        aliases = conn.execute(text(query)).all()
    # Run again on a database that has it: an item set to private and a row that somehow
    # lacks its alias. Only the missing alias is filled; nothing else changes.
    with first.begin() as conn:
        conn.execute(
            text("UPDATE media_item SET visibility = 'private' WHERE id = :i"), {"i": IDS[0]}
        )
        conn.execute(text("UPDATE media_item SET public_id = NULL WHERE id = :i"), {"i": IDS[1]})
    _run_upgrade_function(first)
    with first.connect() as conn:
        assert conn.execute(text(query)).all() == aliases
        visibility = dict(conn.execute(text("SELECT id, visibility FROM media_item")).all())
    assert visibility[IDS[0]] == "private" and visibility[IDS[1]] == "share"
    # Down and up again gives the same aliases, and so does a second, independent database.
    cfg = _alembic_config()
    with first.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0108")
    upgrade(first, "0109")
    with first.connect() as conn:
        assert conn.execute(text(query)).all() == aliases
    second = create_db_engine(tmp_path / "b.db")
    upgrade(second, "0108")
    _fill(second)
    upgrade(second, "0109")
    with second.connect() as conn:
        assert conn.execute(text(query)).all() == aliases
    first.dispose()
    second.dispose()


def test_a_failed_upgrade_leaves_the_database_as_it_was(tmp_path, monkeypatch) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    upgrade(engine, "0108")
    _fill(engine)
    # Every row gets the same alias: the unique index fails after the columns were added.
    module = _load()
    monkeypatch.setattr(module, "public_id_for", lambda ident: "med_same")
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    with (
        pytest.raises(IntegrityError),
        engine.begin() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        module.upgrade()
    with engine.connect() as conn:
        assert "public_id" not in {c["name"] for c in inspect(conn).get_columns("media_item")}
        assert "visibility" not in {c["name"] for c in inspect(conn).get_columns("media_item")}
        assert "media_transfer" not in inspect(conn).get_table_names()
    engine.dispose()


def test_downgrade_drops_what_the_upgrade_added_and_keeps_the_rows(tmp_path) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    upgrade(engine, "0108")
    _fill(engine)
    with engine.connect() as conn:
        before = _items(conn)
        columns = [c["name"] for c in inspect(conn).get_columns("media_item")]
        change_columns = [c["name"] for c in inspect(conn).get_columns("media_change")]
    upgrade(engine, "0109")
    cfg = _alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0108")
    with engine.connect() as conn:
        assert _items(conn) == before
        assert [c["name"] for c in inspect(conn).get_columns("media_item")] == columns
        assert [c["name"] for c in inspect(conn).get_columns("media_change")] == change_columns
        assert "media_transfer" not in inspect(conn).get_table_names()
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    engine.dispose()


def test_the_columns_and_the_transfer_table_are_as_the_schema_says(tmp_path) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    upgrade(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO media_item (id, group_id, sha256, content_type, size, width, height,"
                " phash, display_sha256, thumb_sha256, source, added_at, public_id)"
                " VALUES ('a', 'g', 's', 'image/jpeg', 1, 1, 1, 'p', 'd', 't', 'vs', :at, 'med_x')"
            ),
            {"at": AT},
        )
        assert conn.execute(text("SELECT visibility FROM media_item")).scalar() == "private"
        conn.execute(
            text(
                "INSERT INTO media_transfer (id, token_hash, group_id, size, sha256, created_at,"
                ' updated_at, expires_at) VALUES ("u1", "h1", "g", 5, "s", :at, :at, :at)'
            ),
            {"at": AT},
        )
        row = conn.execute(
            text('SELECT "offset", visibility, strip_location, state FROM media_transfer')
        ).one()
        assert tuple(row) == (0, "private", 1, "open")
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO media_item (id, group_id, sha256, content_type, size, width, height,"
                " phash, display_sha256, thumb_sha256, source, added_at, public_id)"
                " VALUES ('b', 'g', 's2', 'image/jpeg', 1, 1, 1, 'p', 'd', 't', 'vs', :at, 'med_x')"
            ),
            {"at": AT},
        )
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO media_transfer (id, token_hash, group_id, size, sha256, created_at,"
                ' updated_at, expires_at) VALUES ("u2", "h1", "g", 5, "s", :at, :at, :at)'
            ),
            {"at": AT},
        )
    engine.dispose()
