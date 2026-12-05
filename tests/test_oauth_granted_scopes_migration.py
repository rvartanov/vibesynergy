"""Migration 0078 derives what the owner granted each MCP app from its own grants, never
from what the app asked for at registration (#303). Made-up rows only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, text

from vibesynergy.store import db

NOW = datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="microseconds")


def test_granted_scopes_come_from_the_apps_grants(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'before.sqlite'}")
    try:
        db.upgrade(engine, "0077")
        asked = "read sql publish plan.write"
        with engine.begin() as conn:
            for client_id in ("live-app", "old-app", "legacy-app", "no-grants"):
                conn.execute(
                    text(
                        "INSERT INTO oauth_client (client_id, info, created_at, approved_at) "
                        "VALUES (:id, :info, :now, :now)"
                    ),
                    {
                        "id": client_id,
                        "info": json.dumps({"client_id": client_id, "scope": asked}),
                        "now": _iso(NOW - timedelta(days=10)),
                    },
                )
            grants = [
                # live-app: two live tokens; their union is the granted set. The spent one
                # and the expired one held more and do not count.
                ("a1", "access", "live-app", ["read"], NOW + timedelta(hours=1), None, 2),
                ("r1", "refresh", "live-app", ["sql"], NOW + timedelta(days=9), None, 2),
                ("r0", "refresh", "live-app", ["read", "publish"], NOW + timedelta(days=9),
                 NOW - timedelta(days=1), 3),
                ("a0", "access", "live-app", ["plan.write"], NOW - timedelta(hours=1), None, 3),
                # old-app: nothing live; the newest grant is what it last held.
                ("o1", "refresh", "old-app", ["read", "sql"], NOW - timedelta(days=1), None, 5),
                ("o2", "refresh", "old-app", ["read"], NOW - timedelta(days=1), None, 4),
                # legacy-app: the retired single scope still in a live token.
                ("l1", "access", "legacy-app", ["vibesynergy"], NOW + timedelta(hours=1), None, 1),
            ]  # fmt: skip
            for token_hash, kind, client_id, scopes, expires, used, days_ago in grants:
                conn.execute(
                    text(
                        "INSERT INTO oauth_grant (token_hash, kind, client_id, data, expires_at, "
                        "created_at, used_at) VALUES (:h, :kind, :client, :data, :expires, "
                        ":created, :used)"
                    ),
                    {
                        "h": token_hash,
                        "kind": kind,
                        "client": client_id,
                        "data": json.dumps({"scopes": scopes}),
                        "expires": _iso(expires),
                        "created": _iso(NOW - timedelta(days=days_ago)),
                        "used": _iso(used) if used else None,
                    },
                )
        db.upgrade(engine)
        with engine.connect() as conn:
            granted = {
                client_id: json.loads(value) if value else None
                for client_id, value in conn.execute(
                    text("SELECT client_id, granted_scopes FROM oauth_client")
                )
            }
            info = conn.execute(
                text("SELECT info FROM oauth_client WHERE client_id = 'live-app'")
            ).scalar_one()
        assert granted["live-app"] == ["read", "sql"]
        assert granted["old-app"] == ["read"]
        assert granted["legacy-app"] == [
            "read",
            "read.expert",
            "diary.write",
            "coach.write",
            "plan.propose",
            "sync",
            "sql",
        ]
        assert granted["no-grants"] is None
        assert json.loads(info)["scope"] == asked  # the registration is left as it was
    finally:
        engine.dispose()
