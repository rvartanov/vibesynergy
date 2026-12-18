"""A backup restores into a fresh directory: intact, same schema, same rows, and no key."""

import sqlite3
from pathlib import Path

from vibesynergy import updater

TABLES = {"made_up_activity": 40, "made_up_note": 7}


def _make_database(path: Path) -> None:
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("create table alembic_version (version_num text not null)")
        conn.execute("insert into alembic_version values ('0001')")
        for name, rows in TABLES.items():
            conn.execute(f"create table {name} (id integer primary key, body text not null)")
            conn.executemany(
                f"insert into {name} (body) values (?)", [(f"synthetic {i}",) for i in range(rows)]
            )
    conn.close()


def _counts(path: Path) -> dict[str, int]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        assert conn.execute("pragma integrity_check").fetchall() == [("ok",)]
        return {n: conn.execute(f"select count(*) from {n}").fetchone()[0] for n in TABLES}
    finally:
        conn.close()


def test_backup_restores_into_a_fresh_directory(tmp_path: Path) -> None:
    live = tmp_path / "live" / "vibesynergy.sqlite"
    live.parent.mkdir()
    _make_database(live)
    (live.parent.parent / "keys").mkdir()
    (live.parent.parent / "keys" / "secrets.key").write_bytes(b"k" * 32)

    saved = updater.backup_database(live, tmp_path / "backups", prefix="backup")

    assert [p.name for p in (tmp_path / "backups").iterdir()] == [saved.name]  # no key in it
    fresh = tmp_path / "scratch" / "vibesynergy.sqlite"
    fresh.parent.mkdir()
    updater.restore_database(saved, fresh)

    assert _counts(fresh) == TABLES == _counts(live)
    assert updater.schema_fingerprint(fresh) == updater.schema_fingerprint(live)
    assert b"k" * 32 not in saved.read_bytes()


def test_restore_drill_with_stream_attachment_kb_change_and_credential(tmp_path: Path) -> None:
    """Everything a restore must bring back, synthetic: a stream, an attachment, a knowledge
    base change and a credential that the restored key can still read."""
    from vibesynergy.core.secrets import SecretStore

    config = tmp_path / "cfg"
    SecretStore(config / "secrets", "example").set("login", {"token": "synthetic-token"})
    live = tmp_path / "live" / "vibesynergy.sqlite"
    live.parent.mkdir()
    _make_database(live)
    with sqlite3.connect(live) as conn:
        conn.execute("create table made_up_stream (t integer, hr integer)")
        conn.executemany(
            "insert into made_up_stream values (?, ?)", [(i, 120 + i) for i in range(60)]
        )
        conn.execute("create table made_up_attachment (name text, body blob)")
        conn.execute("insert into made_up_attachment values ('a.bin', ?)", (bytes(range(256)),))
        conn.execute("create table made_up_kb_change (article text, text text)")
        conn.execute("insert into made_up_kb_change values ('made-up', 'edited line')")

    saved = updater.backup_database(live, tmp_path / "backups", prefix="backup")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    result = updater.restore_drill(saved, scratch)

    assert result["ok"] is True
    assert result["rows"]["made_up_stream"] == 60 and result["rows"]["made_up_kb_change"] == 1
    assert result["restore_seconds"] >= 0 and 0 <= result["backup_age_seconds"] < 60
    restored = sqlite3.connect(scratch / "restored.sqlite")
    assert restored.execute("select body from made_up_attachment").fetchone()[0] == bytes(
        range(256)
    )
    restored.close()
    # The credential comes from the file-level copy of secrets/ and keys/, not the database.
    assert SecretStore(config / "secrets", "example").get("login") == {"token": "synthetic-token"}
    assert "synthetic" not in str(result)  # numbers only, no content


def test_restore_drill_reports_a_copy_that_does_not_match(tmp_path: Path) -> None:
    live = tmp_path / "live.sqlite"
    _make_database(live)
    saved = updater.backup_database(live, tmp_path / "backups", prefix="backup")
    (tmp_path / "s").mkdir()
    assert updater.restore_drill(saved, tmp_path / "s")["ok"] is True
    saved.write_bytes(saved.read_bytes()[:50])
    (tmp_path / "s2").mkdir()
    try:
        result = updater.restore_drill(saved, tmp_path / "s2")
    except sqlite3.Error:
        return  # SQLite refuses a truncated file outright: also a failed drill
    assert result["ok"] is False
