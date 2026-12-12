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
