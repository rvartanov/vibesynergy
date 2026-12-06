"""Role explanations and 'last used' per connected app (#345). Made-up data only."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import anyio
from alembic import command
from sqlalchemy import create_engine, inspect, select, text, update
from test_oauth import (
    HOST,
    INIT,
    MCP_HEADERS,
    PASSPHRASE,  # noqa: F401  (fixture setup)
    _login,
    setup,  # noqa: F401
)

from vibesynergy.api import oauth
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.portal.app import create_portal_app
from vibesynergy.store import db
from vibesynergy.store.schema import oauth_client

STATIC = Path(oauth.__file__).parents[1] / "portal" / "static"


def _last_used(engine, client_id: str):
    with engine.connect() as conn:
        return conn.execute(
            select(oauth_client.c.last_used_at).where(oauth_client.c.client_id == client_id)
        ).scalar_one()


def test_every_role_has_one_plain_line_that_matches_the_rules() -> None:
    assert set(roles.ROLE_EXPLANATIONS) == set(roles.ROLES) == set(roles.ROLE_LABELS)
    for text_ in roles.ROLE_EXPLANATIONS.values():
        assert text_.endswith(".") and len(text_) < 330
    assert "chat" in roles.ROLE_EXPLANATIONS[roles.PRIMARY]
    assert "chat" in roles.ROLE_EXPLANATIONS[roles.ADVISORY]
    assert "knowledge base" in roles.ROLE_EXPLANATIONS[roles.ADVISORY]
    assert "exactly one" in roles.ROLE_EXPLANATIONS[roles.PRIMARY]


def test_the_portal_serves_the_explanations_and_the_page_shows_them(runtime) -> None:
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from vibesynergy.runtime import Runtime

    rt = Runtime.open(replace(runtime.settings, server={"public_url": HOST}))
    try:
        client = TestClient(create_portal_app(rt), base_url=HOST)
        data = client.get("/api/mcp_clients").json()["data"]
        assert {r["id"]: r["explanation"] for r in data["roles"]} == roles.ROLE_EXPLANATIONS
    finally:
        rt.close()
    js = (STATIC / "js" / "settings_access.js").read_text()
    assert "roleExplanation(access, c.role)" in js and "roleExplanation(access, row.role)" in js
    nl = (STATIC / "i18n" / "nl.json").read_text()
    for line in roles.ROLE_EXPLANATIONS.values():
        assert line.replace('"', '\\"') in nl, line


def test_a_new_app_has_never_been_used_and_an_mcp_call_marks_it(setup) -> None:  # noqa: F811
    rt, client = setup
    tokens = _login(client)
    (app,) = [c for c in oauth.list_clients(rt.engine)]
    assert app["last_used"] is None  # login alone is not a use of the MCP endpoint
    auth = {**MCP_HEADERS, "authorization": f"Bearer {tokens['access_token']}"}
    assert client.post("/vibesynergy/mcp", json=INIT, headers=auth).status_code == 200
    first = _last_used(rt.engine, app["client_id"])
    assert first is not None
    assert oauth.list_clients(rt.engine)[0]["last_used"] == first


def test_last_used_is_written_at_most_once_a_minute(setup) -> None:  # noqa: F811
    rt, client = setup
    tokens = _login(client)
    (app,) = oauth.list_clients(rt.engine)
    from vibesynergy.core.secrets import SecretStore

    provider = oauth.VibeSynergyOAuthProvider(
        rt.engine, SecretStore(rt.settings.secrets_dir, "mcp"), HOST, f"{HOST}/vibesynergy/mcp"
    )
    anyio.run(provider.load_access_token, tokens["access_token"])
    first = _last_used(rt.engine, app["client_id"])
    anyio.run(provider.load_access_token, tokens["access_token"])
    assert _last_used(rt.engine, app["client_id"]) == first  # within the minute: no write
    older = utc_now() - timedelta(minutes=5)
    with rt.engine.begin() as conn:
        conn.execute(
            update(oauth_client)
            .where(oauth_client.c.client_id == app["client_id"])
            .values(last_used_at=older)
        )
    anyio.run(provider.load_access_token, tokens["access_token"])
    assert _last_used(rt.engine, app["client_id"]) > older + timedelta(minutes=4)


def test_a_new_token_has_never_been_used(runtime) -> None:
    oauth.create_personal_access_token(runtime.engine, "Made-up token")
    (row,) = oauth.list_personal_access_tokens(runtime.engine)
    assert row["last_used"] is None


def test_migration_0084_adds_and_drops_the_column(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    try:
        db.upgrade(engine, "0083")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO oauth_client (client_id, info, created_at) "
                    "VALUES ('made-up-app', '{}', '2026-01-01T00:00:00.000000+00:00')"
                )
            )
        assert "last_used_at" not in {
            c["name"] for c in inspect(engine).get_columns("oauth_client")
        }
        db.upgrade(engine, "0084")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT last_used_at FROM oauth_client")).scalar() is None
        assert "last_used_at" in {c["name"] for c in inspect(engine).get_columns("oauth_client")}
        cfg = db._alembic_config()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "0083")
        assert "last_used_at" not in {
            c["name"] for c in inspect(engine).get_columns("oauth_client")
        }
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM oauth_client")).scalar() == 1
    finally:
        engine.dispose()
