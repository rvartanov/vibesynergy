"""Photos and videos for MCP agents, read-only (#624, media PR 1): the ``media.read`` scope,
the metadata tools and the one-time download address.

Synthetic pictures only; nothing leaves the test."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from PIL import Image
from sqlalchemy import select
from test_workout_media import _act, picture, with_location

from vibesynergy.api import oauth
from vibesynergy.api.app import create_app
from vibesynergy.mcp import scopes
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import media_access, workout_media
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log

HOST = "server.example.test"
BASE = f"https://{HOST}"
NOW = datetime(2026, 11, 20, 8, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(media_access, "utc_now", lambda: NOW)


@pytest.fixture
def rt(runtime):
    opened = Runtime.open(replace(runtime.settings, server={"public_url": BASE}))
    yield opened
    opened.close()


@pytest.fixture
def web(rt):
    return TestClient(create_app(rt, with_mcp=False), base_url=BASE)


def _item(rt, seed=1, located=True):
    run = _act(rt, "1", "garmin")
    data = with_location(picture(seed)) if located else picture(seed)
    added = workout_media.add(rt.engine, rt.raw.blobs, run, data, author="portal")
    return run, added["media"], data


def _call(rt, granted, name, arguments):
    async def go():
        tokens = set_connection("pat:reader", scopes=granted, label="Reader")
        try:
            async with Client(build_server(rt)) as client:
                return await client.call_tool(name, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _data(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)["data"]


def _link(rt, media_id, size=None):
    return media_access.issue_link(
        rt.engine, rt.settings.secrets_dir, BASE, media_id, size, client="pat:reader"
    )


def _path(link):
    return link["url"].removeprefix(BASE)


def _rows(rt, prefix="media.link"):
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(select(audit_log).order_by(audit_log.c.id)).mappings()
            if r["action"].startswith(prefix)
        ]


# --- the scope ---------------------------------------------------------------------------


def test_media_read_is_a_scope_nobody_gets_by_default():
    assert "media.read" in scopes.SCOPES and "media.read" in scopes.ADVERTISED_SCOPES
    assert "media.read" not in scopes.LEGACY_EXPANSION
    assert "media.read" not in scopes.COACH_SCOPES
    assert "media.read" not in scopes.expand_scopes(["vibesynergy"])
    assert "media.read" not in oauth.DEFAULT_SCOPES
    assert scopes.expand_scopes(["media.read"]) == ["media.read"]
    assert scopes.SCOPE_LABELS["media.read"] and scopes.SCOPE_DENIED["media.read"]


def test_a_new_token_has_it_only_when_asked(runtime):
    oauth.create_personal_access_token(runtime.engine, "plain")
    oauth.create_personal_access_token(runtime.engine, "media", scopes=["read", "media.read"])
    found = {t["name"]: t["scopes"] for t in oauth.list_personal_access_tokens(runtime.engine)}
    assert "media.read" not in found["plain"]
    assert found["media"] == ["read", "media.read"]


def test_the_tools_need_the_scope(rt):
    _, media_id, _ = _item(rt)
    for name, args in (
        ("vibesynergy_media_list", {"activity_id": "garmin:1"}),
        ("vibesynergy_media_show", {"media_id": media_id}),
        ("vibesynergy_media_download_link", {"media_id": media_id}),
    ):
        denied = _call(rt, frozenset(scopes.expand_scopes(["vibesynergy"])), name, args)
        assert denied.is_error and "isn't allowed to see your photos" in denied.content[0].text
        assert not _call(rt, frozenset({"media.read"}), name, args).is_error
    assert not _rows(rt, "media.link.used")


def test_the_tools_are_read_only(rt):
    server = build_server(rt)
    tools = {t.name: t for t in server._tool_manager.list_tools()}
    for name in ("list", "show", "download_link"):
        found = tools[f"vibesynergy_media_{name}"]
        assert found.annotations.read_only_hint is True
        assert found.annotations.open_world_hint is False
    assert server.vibesynergy_tool_scopes["vibesynergy_media_list"] == "media.read"


# --- the metadata ------------------------------------------------------------------------


def test_list_and_show_give_what_the_store_has(rt):
    run, media_id, data = _item(rt)
    hidden = workout_media.add(rt.engine, rt.raw.blobs, run, picture(2))["media"]
    workout_media.remove(rt.engine, run, hidden)
    listed = _data(
        _call(rt, frozenset({"media.read"}), "vibesynergy_media_list", {"activity_id": run})
    )
    item = listed["media"][0]
    assert [m["id"] for m in listed["media"]] == [item["id"]]  # the hidden one is left out
    assert item["id"].startswith("med_") and item["id"] != media_id  # the opaque alias
    assert item["visibility"] == "private"
    assert item["kind"] == "photo" and item["caption"] is None
    assert item["activity_id"] == listed["activity_id"]
    assert (item["width"], item["height"]) == (480, 640)  # turned upright
    assert item["mime"] == "image/jpeg" and item["size_bytes"] == len(data)
    assert len(item["checksum_sha256"]) == 64
    assert item["origin"] == {"source": "vs", "also_from": []}
    assert item["created"] and item["duration_s"] is None
    assert item["download"]["sizes"] == ["display", "thumb"]
    shown = _data(
        _call(rt, frozenset({"media.read"}), "vibesynergy_media_show", {"media_id": media_id})
    )
    assert shown == item  # the older id is accepted too
    by_alias = _data(
        _call(rt, frozenset({"media.read"}), "vibesynergy_media_show", {"media_id": item["id"]})
    )
    assert by_alias == item
    gone = _call(rt, frozenset({"media.read"}), "vibesynergy_media_show", {"media_id": hidden})
    assert gone.is_error and "no photo or video" in gone.content[0].text


# --- the download link -------------------------------------------------------------------


def test_the_link_serves_the_photo_once_without_its_location(rt, web):
    _, media_id, original = _item(rt)
    assert Image.open(io.BytesIO(original)).getexif().get(0x8825)
    link = _link(rt, media_id)
    assert link["url"].startswith(f"{BASE}/vibesynergy/media/dl/")
    assert link["single_use"] and link["expires_in_s"] == media_access.LINK_TTL_S
    got = web.get(_path(link))
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert got.headers["cache-control"] == "no-store"
    assert "attachment" in got.headers["content-disposition"]
    image = Image.open(io.BytesIO(got.content))
    assert not image.getexif() and image.format == "JPEG"  # no EXIF, so no GPS
    assert b"Exif" not in got.content[:64] and b"GPS" not in got.content
    assert got.content != original
    import hashlib

    assert hashlib.sha256(got.content).hexdigest() == link["sha256"]
    again = web.get(_path(link))
    assert again.status_code == 410 and again.content == b"Gone"
    thumb = web.get(_path(_link(rt, media_id, "thumb")))
    assert max(Image.open(io.BytesIO(thumb.content)).size) == workout_media.THUMB_PX


def test_the_original_is_never_served(rt, web):
    _, media_id, original = _item(rt)
    with pytest.raises(ValueError, match="size must be one of"):
        _link(rt, media_id, "original")
    with pytest.raises(ValueError, match="size must be one of"):
        _link(rt, media_id, "video")  # a photo has no video copy
    for size in ("display", "thumb"):
        body = web.get(_path(_link(rt, media_id, size))).content
        assert body != original and not Image.open(io.BytesIO(body)).getexif()


def test_the_link_expires(rt, web, monkeypatch):
    _, media_id, _ = _item(rt)
    link = _link(rt, media_id)
    late = datetime.fromisoformat(link["expires_at"]) + timedelta(seconds=1)
    monkeypatch.setattr(media_access, "utc_now", lambda: late)
    got = web.get(_path(link))
    assert got.status_code == 410
    row = _rows(rt, "media.link.refused")[-1]
    assert row["outcome"] == "expired" and row["target"] == link["media_id"]
    # Just before the end it still worked.
    fresh = _link(rt, media_id)
    just = datetime.fromisoformat(fresh["expires_at"]) - timedelta(seconds=1)
    monkeypatch.setattr(media_access, "utc_now", lambda: just)
    assert web.get(_path(fresh)).status_code == 200


def test_a_wrong_token_is_refused(rt, web):
    _, media_id, _ = _item(rt)
    link = _link(rt, media_id)
    token = link["url"].rsplit("/", 1)[1]
    payload, _, mac = token.partition(".")
    forged_payload = json.dumps(
        {"m": media_id, "s": "display", "x": 9999999999, "n": "x", "c": "a"}
    )
    import base64

    forged = base64.urlsafe_b64encode(forged_payload.encode()).rstrip(b"=").decode()
    flipped = mac[:-1] + ("A" if mac[-1] != "A" else "B")
    for bad in (
        "garbage",
        f"{payload}.{flipped}",
        f"{forged}.{mac}",
        f"{payload}.",
        f".{mac}",
        token + "x",
        f"{payload}.{mac[:-2]}%C3%A9",  # non-ASCII in the mac: refused, not a 500
        "a" * 2000,
    ):
        got = web.get(f"/vibesynergy/media/dl/{bad}")
        assert got.status_code == 404 and got.content == b"Not found", bad
    assert not _rows(rt, "media.link.used")
    assert web.get(_path(link)).status_code == 200  # the real one is untouched


def test_a_link_from_another_install_is_refused(rt, web, tmp_path):
    _, media_id, _ = _item(rt)
    other = tmp_path / "other-secrets"
    other.mkdir()
    link = media_access.issue_link(
        rt.engine, other, BASE, media_id, None, client="pat:reader", now=NOW
    )
    assert web.get(_path(link)).status_code == 404


def test_a_hidden_item_has_no_link_and_a_hidden_one_after_issue_is_refused(rt, web):
    run, media_id, _ = _item(rt)
    link = _link(rt, media_id)
    workout_media.remove(rt.engine, run, media_id)
    assert web.get(_path(link)).status_code == 404
    with pytest.raises(ValueError, match="no photo or video"):
        _link(rt, media_id)


def test_two_requests_at_once_get_one_file(rt):
    from concurrent.futures import ThreadPoolExecutor

    _, media_id, _ = _item(rt)
    token = _link(rt, media_id)["url"].rsplit("/", 1)[1]

    def use(_):
        try:
            media_access.redeem_link(rt.engine, rt.raw.blobs, rt.settings.secrets_dir, token)
            return "ok"
        except media_access.LinkRefused as exc:
            return exc.reason

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(use, range(8)))
    assert results.count("ok") == 1 and results.count("used") == 7


def test_repeated_refusals_of_one_link_write_one_audit_row(rt, web):
    _, media_id, _ = _item(rt)
    link = _link(rt, media_id)
    assert web.get(_path(link)).status_code == 200
    for _ in range(4):
        assert web.get(_path(link)).status_code == 410
    assert len(_rows(rt, "media.link.refused")) == 1
    other = _link(rt, media_id)  # another link is its own nonce
    assert web.get(_path(other)).status_code == 200
    assert web.get(_path(other)).status_code == 410
    assert len(_rows(rt, "media.link.refused")) == 2


def test_used_stays_used_after_a_restart(rt, web):
    _, media_id, _ = _item(rt)
    link = _link(rt, media_id)
    assert web.get(_path(link)).status_code == 200
    again = TestClient(create_app(rt, with_mcp=False), base_url=BASE)  # a new process's state
    assert again.get(_path(link)).status_code == 410


def test_a_link_needs_the_public_address(runtime):
    _, media_id, _ = _item(runtime)
    result = _call(
        runtime,
        frozenset({"media.read"}),
        "vibesynergy_media_download_link",
        {"media_id": media_id},
    )
    assert result.is_error and "public address" in result.content[0].text


# --- the audit ---------------------------------------------------------------------------


def test_every_call_and_use_is_audited_without_the_token(rt, web):
    run, media_id, _ = _item(rt)
    granted = frozenset({"media.read"})
    _data(_call(rt, granted, "vibesynergy_media_list", {"activity_id": run}))
    _data(_call(rt, granted, "vibesynergy_media_show", {"media_id": media_id}))
    link = _data(_call(rt, granted, "vibesynergy_media_download_link", {"media_id": media_id}))
    path = link["url"].removeprefix(BASE)
    token = path.rsplit("/", 1)[1]
    assert web.get(path).status_code == 200
    assert web.get(path).status_code == 410
    with rt.engine.connect() as conn:
        calls = {
            r.action: r for r in conn.execute(select(audit_log).where(audit_log.c.actor == "mcp"))
        }
    for name in ("list", "show", "download_link"):
        row = calls[f"vibesynergy_media_{name}"]
        assert row.scope == "media.read" and row.client_id == "pat:reader"
        assert row.outcome == "ok"
    assert calls["vibesynergy_media_show"].target == media_id
    issued = _rows(rt, "media.link.issued")
    used = _rows(rt, "media.link.used")
    refused = _rows(rt, "media.link.refused")
    assert len(issued) == 1 and len(used) == 1 and len(refused) == 1
    assert used[0]["detail"]["media_id"] == media_id and used[0]["client_id"] == "pat:reader"
    assert refused[0]["outcome"] == "used" and refused[0]["target"] == issued[0]["target"]
    everything = json.dumps(
        [
            {k: str(v) for k, v in r.items()}
            for r in _rows(rt, "") + [dict(c._mapping) for c in calls.values()]
        ]
    )
    assert token not in everything and token.partition(".")[0] not in everything
    assert link["url"] not in everything
