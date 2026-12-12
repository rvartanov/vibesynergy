"""Migration 0107 turns the single ``mfa`` setting into two flags without losing any account's
choice (#548); synthetic data only."""

from __future__ import annotations

from datetime import UTC, datetime

from alembic import command
from sqlalchemy import text

from vibesynergy.store.db import _alembic_config, create_db_engine, upgrade

AT = datetime(2026, 10, 1, tzinfo=UTC).isoformat()


def _insert(engine, email: str, mfa: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO auth_account (email, mfa, created_at, updated_at)"
                " VALUES (:email, :mfa, :at, :at)"
            ),
            {"email": email, "mfa": mfa, "at": AT},
        )


def _flags(engine) -> dict[str, tuple[int, int]]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT email, mfa_totp, mfa_mail FROM auth_account")).all()
    return {email: (int(a), int(b)) for email, a, b in rows}


def test_each_old_setting_keeps_its_meaning_and_downgrade_restores_it(tmp_path) -> None:
    engine = create_db_engine(tmp_path / "mfa.db")
    upgrade(engine, "0106")
    for email, mfa in (
        ("a@example.test", "none"),
        ("b@example.test", "mail"),
        ("c@example.test", "totp"),
    ):
        _insert(engine, email, mfa)
    upgrade(engine, "0107")
    assert _flags(engine) == {
        "a@example.test": (0, 0),
        "b@example.test": (0, 1),
        "c@example.test": (1, 0),
    }
    with engine.begin() as conn:  # both on: the app wins on the way back
        conn.execute(text("UPDATE auth_account SET mfa_totp = 1, mfa_mail = 1"))
    cfg = _alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0106")
    with engine.connect() as conn:
        rows = dict(conn.execute(text("SELECT email, mfa FROM auth_account")).all())
    assert set(rows.values()) == {"totp"}
    engine.dispose()


def test_upgrade_and_downgrade_keep_rows_that_point_at_the_account(tmp_path) -> None:
    """A filled database: sessions, tokens and passkeys point at the account with foreign
    keys on. The column change must not rebuild ``auth_account`` (a rebuild drops the table
    under those references and fails)."""
    engine = create_db_engine(tmp_path / "filled.db")
    upgrade(engine, "0106")
    _insert(engine, "a@example.test", "totp")
    with engine.begin() as conn:
        account = conn.execute(text("SELECT id FROM auth_account")).scalar_one()
        conn.execute(
            text(
                "INSERT INTO auth_session (id, account_id, created_at, last_seen, expires_at,"
                " mfa_ok, client, agent) VALUES ('s1', :a, :at, :at, :at, 1, 'web', 'test')"
            ),
            {"a": account, "at": AT},
        )
        conn.execute(
            text(
                "INSERT INTO auth_token (hash, account_id, purpose, created_at, expires_at)"
                " VALUES ('t1', :a, 'login', :at, :at)"
            ),
            {"a": account, "at": AT},
        )
        conn.execute(
            text(
                "INSERT INTO auth_passkey (account_id, credential_id, credential, user_handle,"
                " rp_id, name, sign_count, created_at)"
                " VALUES (:a, 'c1', 'x', 'h', 'example.test', 'key', 0, :at)"
            ),
            {"a": account, "at": AT},
        )
    upgrade(engine, "0107")
    assert _flags(engine) == {"a@example.test": (1, 0)}
    cfg = _alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0106")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT mfa FROM auth_account")).scalar_one() == "totp"
        for table in ("auth_session", "auth_token", "auth_passkey"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 1
        assert conn.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()
