"""Per-item visibility, the opaque alias, caption edits and undo (#624, media PR 2).

Rules under test: a new item is private; a share link (list, files, the activities feed)
never shows or serves a private item and names items by their alias; an MCP agent with the
media.read right sees every item that is not removed. Synthetic data only."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_media_access import BASE, _call, _data, _link, _path
from test_workout_media import _act, picture

from vibesynergy.api.app import create_app
from vibesynergy.portal import share
from vibesynergy.query import activity_feed, media_access, workout_media
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log, media_change, media_item

pytestmark = pytest.mark.usefixtures("_clock")


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    from test_media_access import NOW

    monkeypatch.setattr(media_access, "utc_now", lambda: NOW)


@pytest.fixture
def rt(runtime):
    opened = Runtime.open(replace(runtime.settings, server={"public_url": BASE}))
    yield opened
    opened.close()


def _add(rt, run, seed, **kw):
    return workout_media.add(rt.engine, rt.raw.blobs, run, picture(seed), author="portal", **kw)[
        "media"
    ]


def _row(rt, media_id):
    with rt.engine.connect() as conn:
        return dict(
            conn.execute(select(media_item).where(media_item.c.id == media_id)).mappings().one()
        )


def test_a_new_item_is_private_and_has_a_random_alias(rt):
    run = _act(rt, "1", "garmin")
    first, second = _add(rt, run, 1), _add(rt, run, 2)
    a, b = _row(rt, first), _row(rt, second)
    assert a["visibility"] == b["visibility"] == "private"
    assert a["public_id"].startswith("med_") and a["public_id"] != b["public_id"]
    assert a["public_id"] != first and len(a["public_id"]) == 36
    assert _row(rt, _add(rt, run, 3, visibility="share"))["visibility"] == "share"
    with pytest.raises(ValueError, match="visibility"):
        _add(rt, run, 4, visibility="everyone")


def test_both_ids_work_for_the_owner(rt):
    run = _act(rt, "1", "garmin")
    media_id = _add(rt, run, 1)
    alias = _row(rt, media_id)["public_id"]
    workout_media.remove(rt.engine, run, alias)
    assert workout_media.photos(rt.engine, run)["photos"] == []
    workout_media.restore(rt.engine, run, media_id)
    assert workout_media.edit(rt.engine, run, alias, caption="Start") is not None
    assert workout_media.file(rt.engine, rt.raw.blobs, alias, "thumb") == workout_media.file(
        rt.engine, rt.raw.blobs, media_id, "thumb"
    )


# --- edit and undo -----------------------------------------------------------------------


def test_edit_saves_logs_and_undo_takes_it_back(rt):
    run = _act(rt, "1", "garmin")
    media_id = _add(rt, run, 1, caption="Old")
    change = workout_media.edit(
        rt.engine, run, media_id, caption="  Summit  ", visibility="share", author="portal"
    )
    row = _row(rt, media_id)
    assert (row["caption"], row["visibility"]) == ("Summit", "share")
    with rt.engine.connect() as conn:
        logged = (
            conn.execute(select(media_change).where(media_change.c.id == change)).mappings().one()
        )
    assert logged["action"] == "edited" and logged["media_id"] == media_id
    assert logged["detail"] == {
        "caption": {"from": "Old", "to": "Summit"},
        "visibility": {"from": "private", "to": "share"},
    }
    # Saving the same values again writes nothing.
    assert (
        workout_media.edit(rt.engine, run, media_id, caption="Summit", visibility="share") is None
    )
    undone = workout_media.undo(rt.engine, run, change, author="portal")
    row = _row(rt, media_id)
    assert (row["caption"], row["visibility"]) == ("Old", "private")
    with rt.engine.connect() as conn:
        assert (
            conn.scalar(select(media_change.c.action).where(media_change.c.id == undone))
            == "undone"
        )
    # Undone once; a second undo of the same change is refused, and an unknown one too.
    with pytest.raises(ValueError, match="changed again"):
        workout_media.undo(rt.engine, run, change)
    with pytest.raises(LookupError):
        workout_media.undo(rt.engine, run, 99999)
    history = workout_media.photos(rt.engine, run)["history"]
    assert [h["action"] for h in history][:2] == ["undone", "edited"]


def test_undo_does_not_overwrite_a_later_edit(rt):
    run = _act(rt, "1", "garmin")
    media_id = _add(rt, run, 1)
    first = workout_media.edit(rt.engine, run, media_id, caption="One")
    workout_media.edit(rt.engine, run, media_id, caption="Two")
    with pytest.raises(ValueError, match="changed again"):
        workout_media.undo(rt.engine, run, first)
    assert _row(rt, media_id)["caption"] == "Two"


def test_a_caption_can_be_cleared_and_is_capped(rt):
    run = _act(rt, "1", "garmin")
    media_id = _add(rt, run, 1, caption="Old")
    workout_media.edit(rt.engine, run, media_id, caption="")
    assert _row(rt, media_id)["caption"] is None
    workout_media.edit(rt.engine, run, media_id, caption="x" * 900)
    assert len(_row(rt, media_id)["caption"]) == workout_media.MAX_CAPTION
    with pytest.raises(ValueError, match="visibility"):
        workout_media.edit(rt.engine, run, media_id, visibility="nope")


def test_the_portal_routes_edit_and_undo(runtime):
    from test_workout_media import WRITE

    from vibesynergy.portal.app import create_portal_app

    run = _act(runtime, "1", "garmin")
    media_id = _add_rt(runtime, run, 1)
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    body = {"id": run, "media": media_id, "caption": "Top", "visibility": "share"}
    assert client.post("/api/activity-media/edit", json=body).status_code == 403  # no header
    saved = client.post("/api/activity-media/edit", json=body, headers=WRITE)
    data = saved.json()["data"]
    assert data["photos"][0]["caption"] == "Top" and data["photos"][0]["visibility"] == "share"
    undone = client.post(
        "/api/activity-media/undo", json={"id": run, "change": data["change"]}, headers=WRITE
    )
    assert undone.json()["data"]["photos"][0]["visibility"] == "private"
    again = client.post(
        "/api/activity-media/undo", json={"id": run, "change": data["change"]}, headers=WRITE
    )
    assert again.status_code == 400
    bad = client.post(
        "/api/activity-media/edit", json={**body, "visibility": "everyone"}, headers=WRITE
    )
    assert bad.status_code == 422
    same = client.post(
        "/api/activity-media/edit",
        json={**body, "visibility": "private", "caption": ""},
        headers=WRITE,
    )
    assert same.json()["data"]["change"] is None


def _add_rt(rt, run, seed, **kw):
    return workout_media.add(rt.engine, rt.raw.blobs, run, picture(seed), **kw)["media"]


# --- share links -------------------------------------------------------------------------


@pytest.fixture
def shared(rt):
    run = _act(rt, "1", "garmin")
    private = _add(rt, run, 1)
    shown = _add(rt, run, 2, visibility="share")
    candidate = _add(rt, run, 3, visibility="public_candidate")
    code, _ = share.create(rt.engine, "Coach Anna", ["activities"], can_write=False)
    client = TestClient(create_app(rt, with_mcp=False), base_url=BASE)
    return run, private, shown, candidate, client, f"/vibesynergy/share/{code}/api"


def test_a_share_link_never_shows_or_serves_a_private_item(rt, shared):
    run, private, shown, candidate, client, base = shared
    data = client.get(f"{base}/activity-media", params={"id": run}).json()["data"]
    aliases = {_row(rt, m)["public_id"] for m in (shown, candidate)}
    assert {p["id"] for p in data["photos"]} == aliases
    assert not {private, shown, candidate} & {p["id"] for p in data["photos"]}  # aliases only
    assert all("visibility" in p for p in data["photos"])
    for media_id in (private, _row(rt, private)["public_id"]):
        for kind in ("photo",):
            assert client.get(f"{base}/activity-media/{kind}/{media_id}").status_code == 404
    for media_id in (shown, candidate, *aliases):
        assert client.get(f"{base}/activity-media/photo/{media_id}").status_code == 200
    # Every size, and the video route, refuse a private item the same way.
    for media_id in (private, _row(rt, private)["public_id"]):
        for size in ("thumb", "display"):
            got = client.get(f"{base}/activity-media/photo/{media_id}", params={"size": size})
            assert got.status_code == 404
        assert client.get(f"{base}/activity-media/video/{media_id}").status_code == 404
    for media_id in (shown, candidate):
        got = client.get(f"{base}/activity-media/photo/{media_id}", params={"size": "thumb"})
        assert got.status_code == 200
    # The owner still sees all three.
    own = workout_media.photos(rt.engine, run)["photos"]
    assert {p["id"] for p in own} == {private, shown, candidate}


def test_the_activities_feed_on_a_share_link_leaves_private_items_out(rt, shared):
    run, _private, shown, candidate, _, _ = shared
    own = activity_feed.photos_for(rt.engine, [run])[run]
    assert own["count"] == 3
    out = activity_feed.photos_for(rt.engine, [run], shared=True)[run]
    assert out["count"] == 2
    assert {p["id"] for p in out["photos"]} == {
        _row(rt, m)["public_id"] for m in (shown, candidate)
    }
    only_private = _act(rt, "2", "garmin")
    _add(rt, only_private, 9)
    assert activity_feed.photos_for(rt.engine, [only_private], shared=True) == {}


def test_a_share_link_reads_changes_at_once(rt, shared):
    run, private, shown, _, client, base = shared
    workout_media.edit(rt.engine, run, private, visibility="share")
    workout_media.edit(rt.engine, run, shown, visibility="private")
    data = client.get(f"{base}/activity-media", params={"id": run}).json()["data"]
    assert {p["id"] for p in data["photos"]} >= {_row(rt, private)["public_id"]}
    assert _row(rt, shown)["public_id"] not in {p["id"] for p in data["photos"]}
    assert client.get(f"{base}/activity-media/photo/{shown}").status_code == 404


# --- MCP ---------------------------------------------------------------------------------


def test_an_mcp_agent_with_media_read_sees_every_item_that_is_not_removed(rt):
    run = _act(rt, "1", "garmin")
    private = _add(rt, run, 1)
    shown = _add(rt, run, 2, visibility="share")
    gone = _add(rt, run, 3, visibility="share")
    workout_media.remove(rt.engine, run, gone)
    granted = frozenset({"media.read"})
    listed = _data(_call(rt, granted, "vibesynergy_media_list", {"activity_id": run}))["media"]
    assert {m["id"]: m["visibility"] for m in listed} == {
        _row(rt, private)["public_id"]: "private",
        _row(rt, shown)["public_id"]: "share",
    }
    # A download link for a private item is issued, redeemed once, and carries its bytes.
    web = TestClient(create_app(rt, with_mcp=False), base_url=BASE)
    link = _link(rt, _row(rt, private)["public_id"])
    assert link["media_id"] == _row(rt, private)["public_id"]
    got = web.get(_path(link))
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert web.get(_path(link)).status_code == 410
    # By the older id too; a removed item has no link.
    assert _link(rt, private)["media_id"] == _row(rt, private)["public_id"]
    with pytest.raises(ValueError, match="no photo or video"):
        _link(rt, gone)
    # A link issued for an item that is private is not a share link: hiding it afterwards
    # (removing it) stops the download at the next use.
    again = _link(rt, private)
    workout_media.remove(rt.engine, run, private)
    assert web.get(_path(again)).status_code == 404
    json.dumps(listed)


def test_a_refused_link_is_audited_under_the_alias(rt):
    run = _act(rt, "1", "garmin")
    item = _add(rt, run, 1)
    alias = _row(rt, item)["public_id"]
    web = TestClient(create_app(rt, with_mcp=False), base_url=BASE)
    link = _link(rt, item)
    workout_media.remove(rt.engine, run, item)
    assert web.get(_path(link)).status_code == 404
    with rt.engine.connect() as conn:
        targets = set(
            conn.execute(select(audit_log.c.target).where(audit_log.c.action.like("%refus%")))
            .scalars()
            .all()
        )
    assert alias in targets and item not in targets


def test_startup_gives_a_row_without_an_alias_the_migration_alias(rt):
    import importlib.util
    from pathlib import Path

    run = _act(rt, "1", "garmin")
    item = _add(rt, run, 1)
    with rt.engine.begin() as conn:
        conn.execute(update(media_item).where(media_item.c.id == item).values(public_id=None))
    assert workout_media.backfill_public_ids(rt.engine) == 1
    assert workout_media.backfill_public_ids(rt.engine) == 0
    path = (
        Path(workout_media.__file__).parents[1]
        / "store/migrations/versions/0109_media_visibility.py"
    )
    spec = importlib.util.spec_from_file_location("m0109", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert _row(rt, item)["public_id"] == mod.public_id_for(item)
