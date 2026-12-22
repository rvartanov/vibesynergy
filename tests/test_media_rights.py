"""Photo and video rights per connection (#624, media PR 4): the media.delete scope, the
update, restore and delete tools, and the Settings switches with their audit. Synthetic data."""

from __future__ import annotations

import json
from dataclasses import replace

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from sqlalchemy import select
from test_workout_media import _act, picture

from vibesynergy.api import oauth
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import scopes
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import media_rights, workout_media
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import media_item, oauth_client

HOST = "https://server.example.test"
WRITE = {"x-vibesynergy": "portal", "origin": HOST}


@pytest.fixture
def rt(runtime):
    opened = Runtime.open(replace(runtime.settings, server={"public_url": HOST}))
    yield opened
    opened.close()


def _call(rt, name, arguments, granted, client="pat:agent"):
    async def go():
        tokens = set_connection(client, scopes=frozenset(granted), label="Agent")
        try:
            async with Client(build_server(rt)) as mcp:
                return await mcp.call_tool(name, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _data(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)["data"]


@pytest.fixture
def item(rt):
    act = _act(rt, "9001", "garmin")
    stored = workout_media.add(rt.engine, rt.raw.blobs, act, picture(1), caption="First")
    with rt.engine.connect() as conn:
        alias = conn.scalar(
            select(media_item.c.public_id).where(media_item.c.id == stored["media"])
        )
    return act, stored["media"], alias


def test_media_delete_is_a_scope_nobody_has_by_default() -> None:
    assert "media.delete" in scopes.SCOPES
    assert "media.delete" in scopes.OPT_IN_SCOPES
    assert "media.delete" not in scopes.expand_scopes(["vibesynergy"])
    assert "media.delete" not in oauth.DEFAULT_SCOPES
    assert scopes.SCOPE_LABELS["media.delete"] and scopes.SCOPE_DENIED["media.delete"]


def test_update_changes_caption_and_visibility_and_reads_back(rt, item) -> None:
    _, _, alias = item
    out = _data(
        _call(
            rt,
            "vibesynergy_media_update",
            {"media_id": alias, "caption": "Finish line", "visibility": "share"},
            {"media.write"},
        )
    )
    assert out["state"] == "updated"
    assert out["caption"] == "Finish line" and out["visibility"] == "share"
    again = _data(
        _call(
            rt,
            "vibesynergy_media_update",
            {"media_id": alias, "caption": "Finish line"},
            {"media.write"},
        )
    )
    assert again["state"] == "unchanged"
    bad = _call(
        rt, "vibesynergy_media_update", {"media_id": alias, "visibility": "world"}, {"media.write"}
    )
    assert bad.is_error
    empty = _call(rt, "vibesynergy_media_update", {"media_id": alias}, {"media.write"})
    assert empty.is_error


def test_read_scope_cannot_change_or_hide(rt, item) -> None:
    _, _, alias = item
    for tool, scope_needed in (
        ("vibesynergy_media_update", {"caption": "x"}),
        ("vibesynergy_media_restore", {}),
        ("vibesynergy_media_delete", {}),
    ):
        denied = _call(rt, tool, {"media_id": alias, **scope_needed}, {"read", "media.read"})
        assert denied.is_error and "isn't allowed" in denied.content[0].text, tool


def test_write_scope_cannot_hide_and_delete_scope_cannot_edit(rt, item) -> None:
    _, _, alias = item
    assert _call(rt, "vibesynergy_media_delete", {"media_id": alias}, {"media.write"}).is_error
    assert _call(
        rt, "vibesynergy_media_update", {"media_id": alias, "caption": "x"}, {"media.delete"}
    ).is_error


def test_delete_hides_and_never_erases_and_restore_brings_it_back(rt, item) -> None:
    act, media_id, alias = item
    hidden = _data(_call(rt, "vibesynergy_media_delete", {"media_id": alias}, {"media.delete"}))
    assert hidden["state"] == "hidden" and hidden["hidden"] is True
    again = _data(_call(rt, "vibesynergy_media_delete", {"media_id": alias}, {"media.delete"}))
    assert again["state"] == "already_hidden"
    listed = _data(_call(rt, "vibesynergy_media_list", {"activity_id": act}, {"media.read"}))
    assert listed["media"] == []
    with rt.engine.connect() as conn:  # the row and its blob are still there
        row = conn.execute(select(media_item).where(media_item.c.id == media_id)).one()
    assert row.removed_at is not None
    back = _data(_call(rt, "vibesynergy_media_restore", {"media_id": alias}, {"media.write"}))
    assert back["state"] == "restored" and back["hidden"] is False
    assert (
        _data(_call(rt, "vibesynergy_media_restore", {"media_id": alias}, {"media.write"}))["state"]
        == "already_visible"
    )


def test_unknown_item_is_a_plain_error(rt) -> None:
    out = _call(rt, "vibesynergy_media_delete", {"media_id": "med_nope"}, {"media.delete"})
    assert out.is_error and "no photo or video" in out.content[0].text


def test_the_calls_are_in_the_audit_log_and_the_connection_activity(rt, item) -> None:
    _, _, alias = item
    _call(rt, "vibesynergy_media_delete", {"media_id": alias}, {"media.delete"}, client="pat:abc")
    events = media_rights.activity(rt.engine, "pat:abc")
    assert [e["action"] for e in events] == ["vibesynergy_media_delete"]
    assert events[0]["target"] == alias and events[0]["scope"] == "media.delete"
    assert media_rights.activity(rt.engine, "pat:other") == []


# --- the Settings switches ---------------------------------------------------------------


PHRASE = "correct horse battery"


@pytest.fixture
def portal(rt):
    from vibesynergy.core.secrets import SecretStore

    oauth.set_passphrase(SecretStore(rt.settings.secrets_dir, "mcp"), PHRASE)
    return TestClient(create_portal_app(rt), base_url=HOST)


def _token(rt, name="Agent", scopes_=("read",)):
    oauth.create_personal_access_token(rt.engine, name, scopes=list(scopes_), days=30)
    row = next(r for r in oauth.list_personal_access_tokens(rt.engine) if r["name"] == name)
    return row


def _row(portal, client_id):
    data = portal.get("/api/mcp_clients").json()["data"]
    rows = data["tokens"] + data["clients"]
    return next(
        r for r in rows if r.get("id", r.get("client_id")) == client_id.removeprefix("pat:")
    )


def test_a_right_is_given_and_taken_away_for_a_token_and_audited(rt, portal) -> None:
    token = _token(rt)
    cid = f"pat:{token['id']}"
    assert _row(portal, cid)["media"] == []
    given = portal.post(
        "/api/mcp/media_rights",
        json={"client_id": cid, "scope": "media.delete", "on": True, "passphrase": PHRASE},
        headers=WRITE,
    )
    assert given.status_code == 200, given.text
    assert _row(portal, cid)["media"] == ["media.delete"]
    taken = portal.post(
        "/api/mcp/media_rights",
        json={"client_id": cid, "scope": "media.delete", "on": False},
        headers=WRITE,
    )
    assert taken.status_code == 200, taken.text
    assert _row(portal, cid)["media"] == []
    events = portal.get("/api/mcp/media_activity", params={"client_id": cid}).json()["data"]
    assert [(e.get("granted"), e.get("withdrawn")) for e in events["events"]] == [
        ([], ["media.delete"]),
        (["media.delete"], []),
    ]


def test_withdrawing_a_right_stops_the_token_at_once(rt, portal, item) -> None:
    _, _, alias = item
    token = _token(rt, scopes_=("read", "media.delete"))
    cid = f"pat:{token['id']}"
    assert _data(_call(rt, "vibesynergy_media_delete", {"media_id": alias}, {"media.delete"}, cid))
    portal.post(
        "/api/mcp/media_rights",
        json={"client_id": cid, "scope": "media.delete", "on": False},
        headers=WRITE,
    )
    stored = oauth.list_personal_access_tokens(rt.engine)
    assert "media.delete" not in next(r for r in stored if r["id"] == token["id"])["scopes"]


def test_unknown_right_connection_or_revoked_token_is_refused(rt, portal) -> None:
    token = _token(rt)
    cid = f"pat:{token['id']}"
    for body in (
        {"client_id": cid, "scope": "sql", "on": True, "passphrase": PHRASE},
        {"client_id": "pat:nope", "scope": "media.read", "on": True, "passphrase": PHRASE},
        {"client_id": "nobody", "scope": "media.read", "on": True, "passphrase": PHRASE},
    ):
        assert portal.post("/api/mcp/media_rights", json=body, headers=WRITE).status_code >= 400
    oauth.revoke_personal_access_token(rt.engine, token["id"])
    assert (
        portal.post(
            "/api/mcp/media_rights",
            json={"client_id": cid, "scope": "media.read", "on": True, "passphrase": PHRASE},
            headers=WRITE,
        ).status_code
        >= 400
    )


def test_giving_a_right_needs_the_confirmation_taking_it_away_does_not(rt, portal) -> None:
    token = _token(rt, scopes_=("read", "media.read"))
    cid = f"pat:{token['id']}"
    body = {"client_id": cid, "scope": "media.write", "on": True}
    assert portal.post("/api/mcp/media_rights", json=body, headers=WRITE).status_code >= 400
    ok = portal.post("/api/mcp/media_rights", json={**body, "passphrase": PHRASE}, headers=WRITE)
    assert ok.status_code == 200, ok.text
    off = portal.post("/api/mcp/media_rights", json={**body, "on": False}, headers=WRITE)
    assert off.status_code == 200, off.text


def test_an_app_loses_a_right_at_once_but_only_may_ask_for_one(rt, portal) -> None:
    client_id = "app-1"
    with rt.engine.begin() as conn:
        conn.execute(
            oauth_client.insert().values(
                client_id=client_id,
                info={"client_name": "Agent app", "scope": "read media.read media.delete"},
                created_at=utc_now(),
                approved_at=utc_now(),
                granted_scopes=["read", "media.read", "media.delete"],
            )
        )
    row = _row(portal, client_id)
    assert row["media"] == ["media.read", "media.delete"]
    off = portal.post(
        "/api/mcp/media_rights",
        json={"client_id": client_id, "scope": "media.delete", "on": False},
        headers=WRITE,
    )
    assert off.status_code == 200, off.text
    row = _row(portal, client_id)
    assert row["media"] == ["media.read"] and "media.delete" not in row["media_offered"]
    on = portal.post(
        "/api/mcp/media_rights",
        json={"client_id": client_id, "scope": "media.write", "on": True, "passphrase": PHRASE},
        headers=WRITE,
    )
    assert on.status_code == 200, on.text
    row = _row(portal, client_id)
    assert "media.write" not in row["media"] and "media.write" in row["media_offered"]
    events = media_rights.activity(rt.engine, client_id)
    assert [e["withdrawn"] for e in events if "withdrawn" in e] == [["media.delete"]]
