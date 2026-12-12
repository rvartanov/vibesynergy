"""Migrations run on a filled database with foreign keys on (#556).

An empty database hides batch rebuilds that drop a table other tables point at (the cause of
the 0107 failure). This test builds the schema a few revisions before head, puts a synthetic
row in every table (parents first), upgrades to head, and checks that no row was lost and no
foreign key is broken, also after one step back. Synthetic data only."""

from __future__ import annotations

from typing import Any

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text

from vibesynergy.store.db import _alembic_config, create_db_engine, current_revision, upgrade

STEPS_BEHIND_HEAD = 3
AT = "2026-10-01T00:00:00+00:00"


def _base_revision(steps: int) -> str:
    """The revision ``steps`` before head, so the test keeps working as migrations land."""
    scripts = ScriptDirectory.from_config(_alembic_config())
    revisions = [rev.revision for rev in scripts.walk_revisions()]  # head first
    return revisions[min(steps, len(revisions) - 1)]


def _tables(conn) -> list[str]:
    rows = conn.execute(
        text(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
        )
    )
    return sorted(r[0] for r in rows)


def _fk_order(conn, tables: list[str]) -> list[str]:
    """Tables sorted so a referenced table comes before the tables that point at it."""
    parents = {
        t: {r[2] for r in conn.exec_driver_sql(f'PRAGMA foreign_key_list("{t}")') if r[2] != t}
        for t in tables
    }
    ordered: list[str] = []
    while len(ordered) < len(tables):
        ready = [t for t in tables if t not in ordered and parents[t] <= set(ordered)]
        assert ready, "foreign key cycle between tables"
        ordered.extend(ready)
    return ordered


def _value(col_type: str, name: str, n: int) -> Any:
    kind = col_type.upper()
    if "INT" in kind or "BOOL" in kind:
        return n
    if any(k in kind for k in ("REAL", "FLOA", "DOUB", "NUMERIC", "DECIMAL")):
        return n + 0.5
    if any(k in kind for k in ("DATE", "TIME")):
        return AT
    if "JSON" in kind:
        return "{}"
    return f"{name}-{n}"


def _fill(conn, tables: list[str]) -> None:
    """Make sure every table holds at least one synthetic row, parents first."""
    rows: dict[str, dict[str, Any]] = {}
    for table in _fk_order(conn, tables):
        fks = {
            r[3]: (r[2], r[4])
            for r in conn.exec_driver_sql(f'PRAGMA foreign_key_list("{table}")')
            if r[2] != table
        }
        values: dict[str, Any] = {}
        for _, name, col_type, notnull, default, pk in conn.exec_driver_sql(
            f'PRAGMA table_info("{table}")'
        ):
            if name in fks:
                parent, parent_col = fks[name]
                if parent_col is None:  # points at the parent's primary key
                    parent_col = next(
                        r[1] for r in conn.exec_driver_sql(f'PRAGMA table_info("{parent}")') if r[5]
                    )
                values[name] = rows[parent][parent_col]
            elif (notnull or pk) and default is None:
                values[name] = _value(col_type or "", name, 1)
        cols = ", ".join(f'"{c}"' for c in values)
        marks = ", ".join(f":{c}" for c in values)
        # OR IGNORE: some tables already hold a row seeded by a migration
        conn.execute(text(f'INSERT OR IGNORE INTO "{table}" ({cols}) VALUES ({marks})'), values)
        rows[table] = dict(conn.execute(text(f'SELECT * FROM "{table}" LIMIT 1')).mappings().one())


def _counts(engine: Engine, tables: list[str]) -> dict[str, int]:
    with engine.connect() as conn:
        return {t: conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar_one() for t in tables}


def _violations(engine: Engine) -> list[Any]:
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        return list(conn.exec_driver_sql("PRAGMA foreign_key_check"))


def test_upgrade_and_downgrade_keep_a_filled_database_intact(tmp_path) -> None:
    base = _base_revision(STEPS_BEHIND_HEAD)
    engine = create_db_engine(tmp_path / "filled.db")
    upgrade(engine, base)
    with engine.begin() as conn:
        tables = _tables(conn)
        _fill(conn, tables)
    assert len(tables) > 20
    before = _counts(engine, tables)
    assert all(n >= 1 for n in before.values()), before
    assert _violations(engine) == []

    upgrade(engine)
    assert _violations(engine) == []
    with engine.connect() as conn:
        still_there = set(_tables(conn))
    after = _counts(engine, [t for t in tables if t in still_there])
    for table, count in after.items():
        assert count >= before[table], f"{table} lost rows in the upgrade"

    head = current_revision(engine)
    assert head != base
    cfg = _alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "-1")
    assert current_revision(engine) != head
    assert _violations(engine) == []
    engine.dispose()
