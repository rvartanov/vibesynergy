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
