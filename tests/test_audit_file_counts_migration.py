"""Migration 0119: old rows of the audit log keep the number of files, not their content.
Synthetic data only."""

from __future__ import annotations

import json

from alembic import command
from sqlalchemy import text

from vibesynergy.store.db import _alembic_config, create_db_engine, upgrade

AT = "2026-10-01T08:00:00.000000+00:00"
REPLY = "vibesynergy_chat_reply"
SECRET = "made-up words in a file "


def _rows(engine) -> dict[int, tuple]:
    with engine.connect() as conn:
        found = conn.execute(text("SELECT id, at, actor, action, detail, ms FROM audit_log"))
        return {r.id: (r.at, r.actor, r.action, json.loads(r.detail), r.ms) for r in found}


def test_old_rows_keep_only_the_number_of_files(tmp_path):
    path = tmp_path / "test.db"
    engine = create_db_engine(path)
    upgrade(engine, "0118")
    # Long enough for overflow pages, which the change gives back to the file.
    files = [{"name": "één.txt", "text": SECRET * 4000}, {"name": "b", "rows": [["a", 1.5]]}]
    kept = {"text": 'Hoi "jij": é\n', "in_reply_to": 7, "proposal": None}
    details = [
        (REPLY, {"arguments": {**kept, "files": files}, "outcome": "ok", "ms": 3}),
        (REPLY, {"arguments": {**kept, "files": []}, "outcome": "ok", "ms": 3}),
        (REPLY, {"arguments": {**kept, "files": 2}, "outcome": "ok", "ms": 3}),
        (REPLY, {"arguments": {**kept, "files": None}, "outcome": "ok", "ms": 3}),
        (REPLY, {"arguments": kept, "outcome": "ok", "ms": 3}),
        ("some_other_action", {"arguments": {"files": ["a", "b"]}}),
        ("chat.file.make", {"kind": "file"}),
    ]
    with engine.begin() as conn:
        for action, detail in details:
            conn.execute(
                text(
                    "INSERT INTO audit_log (at, actor, action, detail, ms)"
                    " VALUES (:at, 'mcp', :action, :detail, 3)"
                ),
                {"at": AT, "action": action, "detail": json.dumps(detail)},
            )
    before = _rows(engine)

    upgrade(engine, "0119")

    after = _rows(engine)
    expected = {n: (*row[:3], json.loads(json.dumps(row[3])), row[4]) for n, row in before.items()}
    expected[1][3]["arguments"]["files"] = 2
    expected[2][3]["arguments"]["files"] = 0
    assert after == expected

    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
    with engine.begin() as conn:
        command.downgrade(_config(conn), "0118")
    upgrade(engine, "0119")  # again: a number stays a number
    assert _rows(engine) == expected

    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
    engine.dispose()
    assert SECRET.encode() not in path.read_bytes()


def _config(conn):
    config = _alembic_config()
    config.attributes["connection"] = conn
    return config
