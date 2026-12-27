"""Upload transfer for MCP agents (#624, media PR 3): the media.write scope, the one-time
address, chunks and resume, the checks at finish, quota, duplicates, the stripped place and
the audit trail. Synthetic pictures only."""

from __future__ import annotations

import hashlib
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

from vibesynergy.api import access_log, oauth
from vibesynergy.api.app import create_app
from vibesynergy.core.config import ConfigError, _validate
from vibesynergy.mcp import scopes
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import media_access, media_upload, workout_media
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log, media_transfer

HOST = "server.example.test"
BASE = f"https://{HOST}"
START = datetime(2026, 11, 20, 8, tzinfo=UTC)
WRITE = frozenset({"media.write"})


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    found = Clock()
    for module in (media_upload, media_access):
        monkeypatch.setattr(module, "utc_now", found)
    return found


@pytest.fixture
def rt(runtime):
    opened = Runtime.open(replace(runtime.settings, server={"public_url": BASE}))
    yield opened
    opened.close()


@pytest.fixture
def web(rt):
    return TestClient(create_app(rt, with_mcp=False), base_url=BASE)


def _call(rt, name, arguments, granted=WRITE, client="pat:agent"):
    async def go():
        tokens = set_connection(client, scopes=granted, label="Agent")
        try:
            async with Client(build_server(rt)) as mcp:
                return await mcp.call_tool(name, arguments)
        finally:
            reset_connection(tokens)

    return anyio.run(go)


def _data(result):
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)["data"]


def _start(rt, activity, data, **over):
    args = {
        "activity_id": activity,
        "kind": "photo",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "mime": "image/jpeg",
        **over,
    }
    return _call(rt, "vibesynergy_media_upload_start", args)


def _finish(rt, upload_id, client="pat:agent"):
    return _call(rt, "vibesynergy_media_upload_finish", {"upload_id": upload_id}, client=client)


def _path(started):
    return started["url"].removeprefix(BASE)


def _put(web, started, data, first=0, last=None, **headers):
    last = len(data) - 1 if last is None else last
    return web.put(
        _path(started),
        content=data[first : last + 1],
        headers={"Content-Range": f"bytes {first}-{last}/{started['size']}", **headers},
    )


def _rows(rt, prefix="media.upload"):
    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(select(audit_log).order_by(audit_log.c.id)).mappings()
            if r["action"].startswith(prefix)
        ]


def _state(rt, upload_id):
    with rt.engine.connect() as conn:
        return conn.execute(
            select(media_transfer.c.state, media_transfer.c.offset).where(
                media_transfer.c.id == upload_id
            )
        ).one()


def _used(rt, client="pat:agent"):
    with rt.engine.connect() as conn:
        return media_upload._used(conn, client, START - timedelta(days=1))[0]


def _count(rt):
    with rt.engine.connect() as conn:
        return len(conn.execute(select(media_transfer.c.id)).all())


@pytest.fixture
def run(rt):
    return _act(rt, "1", "garmin")


# --- the scope ----------------------------------------------------------------------------


def test_media_write_is_an_opt_in_scope():
    assert "media.write" in scopes.SCOPES and "media.write" in scopes.OPT_IN_SCOPES
    assert "media.write" not in scopes.LEGACY_EXPANSION
    assert "media.write" not in scopes.COACH_SCOPES
    assert "media.write" not in scopes.expand_scopes(["vibesynergy"])
    assert "media.write" not in oauth.DEFAULT_SCOPES
    assert "media.write" not in scopes.READ_SCOPES
    assert scopes.SCOPE_LABELS["media.write"] and scopes.SCOPE_DENIED["media.write"]


def test_the_tools_need_the_scope(rt, run):
    data = picture(1)
    for granted in (frozenset({"media.read"}), frozenset(scopes.expand_scopes(["vibesynergy"]))):
        denied = _call(
            rt,
            "vibesynergy_media_upload_start",
            {
                "activity_id": run,
                "kind": "photo",
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "mime": "image/jpeg",
            },
            granted=granted,
        )
        assert denied.is_error and "isn't allowed to add or change photos" in denied.content[0].text
        gone = _call(rt, "vibesynergy_media_upload_finish", {"upload_id": "ul_x"}, granted=granted)
        assert gone.is_error and "isn't allowed to add or change photos" in gone.content[0].text
    assert not _rows(rt)


def test_the_tools_are_writes_and_have_no_visibility_argument(rt):
    server = build_server(rt)
    tools = {t.name: t for t in server._tool_manager.list_tools()}
    for name in ("start", "finish"):
        found = tools[f"vibesynergy_media_upload_{name}"]
        assert found.annotations.read_only_hint is False
        assert server.vibesynergy_tool_scopes[found.name] == "media.write"
    assert "visibility" not in tools["vibesynergy_media_upload_start"].parameters["properties"]


# --- a whole upload -----------------------------------------------------------------------


def test_upload_start_chunks_finish_and_read_back(rt, web, run):
    data = with_location(picture(1))
    started = _data(_start(rt, run, data, caption="Top of the hill"))
    assert started["url"].startswith(f"{BASE}/vibesynergy/media/ul/")
    assert started["offset"] == 0 and started["strip_location"] is True
    cut = len(data) // 2
    first = _put(web, started, data, 0, cut - 1)
    assert first.status_code == 200 and first.json() == {
        "offset": cut,
        "size": len(data),
        "complete": False,
    }
    early = _finish(rt, started["upload_id"])
    assert early.is_error and f"{cut} of {len(data)}" in early.content[0].text
    done = _put(web, started, data, cut)
    assert done.json()["complete"] is True
    stored = _data(_finish(rt, started["upload_id"]))
    media = stored["media"]
    assert stored["state"] == "stored" and media["id"].startswith("med_")
    assert media["caption"] == "Top of the hill" and media["visibility"] == "private"
    assert media["kind"] == "photo" and media["mime"] == "image/jpeg"
    assert media["origin"]["source"] == "vs"
    listed = media_access.listing(rt.engine, run)["media"]
    assert [m["id"] for m in listed] == [media["id"]]
    assert _state(rt, started["upload_id"]).state == "complete"
    assert not media_upload._part(rt.raw.blobs, started["upload_id"]).exists()
    again = _data(_finish(rt, started["upload_id"]))  # asking twice says the same
    assert again["media"]["id"] == media["id"] and again["repeated"] is True
    assert len(listed) == 1


def test_an_agent_upload_always_lands_as_private(rt, web, run):
    data = picture(2)
    started = _data(_start(rt, run, data))
    assert started["visibility"] == "private"
    assert _put(web, started, data).status_code == 200
    assert _data(_finish(rt, started["upload_id"]))["media"]["visibility"] == "private"
    ignored = _data(_start(rt, run, picture(3), visibility="share"))  # not an argument any more
    assert ignored["visibility"] == "private"


# --- resume -------------------------------------------------------------------------------


def test_resume_after_a_partial_upload(rt, web, run):
    data = picture(4)
    started = _data(_start(rt, run, data))
    head = web.head(_path(started))
    assert head.status_code == 200 and head.headers["upload-offset"] == "0"
    assert _put(web, started, data, 0, 999).status_code == 200
    # the connection broke: ask where the server is
    got = web.get(_path(started))
    assert got.json()["offset"] == 1000 and got.headers["upload-offset"] == "1000"
    # a chunk at the wrong place is refused and says where to continue
    wrong = _put(web, started, data, 500)
    assert wrong.status_code == 409 and wrong.json()["offset"] == 1000
    assert _put(web, started, data, 1000).json()["complete"] is True
    assert _data(_finish(rt, started["upload_id"]))["media"]["size_bytes"] == len(data)


def test_a_lost_address_is_given_again_with_the_progress(rt, web, run):
    data = picture(5)
    first = _data(_start(rt, run, data))
    _put(web, first, data, 0, 99)
    second = _data(_start(rt, run, data))
    assert second["resumed"] is True and second["url"] == first["url"]
    assert second["upload_id"] == first["upload_id"] and second["offset"] == 100
    assert _used(rt) == len(data)  # counted once


def test_a_chunk_that_dies_half_way_leaves_the_offset(rt, web, run, monkeypatch):
    data = picture(6)
    started = _data(_start(rt, run, data))
    short = web.put(
        _path(started),
        content=data[:500],
        headers={"Content-Range": f"bytes 0-999/{len(data)}"},
    )
    assert short.status_code in (400, 500) or short.is_error
    assert _state(rt, started["upload_id"]).offset == 0
    assert _put(web, started, data).json()["complete"] is True


# --- the address --------------------------------------------------------------------------


def test_forged_and_malformed_addresses_are_plain_404s_and_not_stored(rt, web, run):
    data = picture(7)
    started = _data(_start(rt, run, data))
    payload = started["url"].rsplit("/", 1)[1].partition(".")[0]
    for token in (
        f"{payload}.AAAA",
        "nonsense",
        f"{payload}.{'A' * 600}",
        # a download address's signature is not an upload address's
        media_access._b64(b'{"t":"x"}') + ".x",
    ):
        got = web.put(f"/vibesynergy/media/ul/{token}", content=data)
        assert got.status_code == 404, token
        assert web.get(f"/vibesynergy/media/ul/{token}").status_code == 404
    assert _state(rt, started["upload_id"]).offset == 0
    assert not _rows(rt, "media.upload.refused")  # guesses only go to the log


def test_a_download_signature_does_not_pass_for_an_upload(rt, web, run):
    data = picture(7)
    started = _data(_start(rt, run, data))
    payload = started["url"].rsplit("/", 1)[1].partition(".")[0]
    key = media_access._key(rt.settings.secrets_dir)
    forged = f"{payload}.{media_access._mac(key, payload)}"  # no "ul:" prefix
    assert web.put(f"/vibesynergy/media/ul/{forged}", content=data).status_code == 404


def test_an_expired_address_is_refused_once_audited_and_cleaned(rt, web, run, clock):
    data = picture(8)
    started = _data(_start(rt, run, data))
    _put(web, started, data, 0, 99)
    part = media_upload._part(rt.raw.blobs, started["upload_id"])
    assert part.exists()
    clock.now = START + timedelta(seconds=media_upload.TTL_S + 1)
    for _ in range(3):
        assert _put(web, started, data, 100).status_code == 410
    refused = _rows(rt, "media.upload.refused")
    assert len(refused) == 1 and refused[0]["outcome"] == "expired"
    assert refused[0]["target"] == started["upload_id"]
    assert not part.exists() and _state(rt, started["upload_id"]).state == "expired"
    late = _finish(rt, started["upload_id"])
    assert late.is_error and "expired" in late.content[0].text


def test_every_chunk_extends_the_address(rt, web, run, clock):
    data = picture(9)
    started = _data(_start(rt, run, data))
    for step in range(3):
        clock.now = START + timedelta(seconds=(media_upload.TTL_S - 60) * (step + 1))
        assert _put(web, started, data, step * 10, step * 10 + 9).status_code == 200


def test_a_used_address_is_refused(rt, web, run):
    data = picture(10)
    started = _data(_start(rt, run, data))
    _put(web, started, data)
    _data(_finish(rt, started["upload_id"]))
    again = _put(web, started, data)
    assert again.status_code == 410 and again.json() == {"error": "Gone"}
    assert web.get(_path(started)).status_code == 410
    refused = _rows(rt, "media.upload.refused")
    assert [r["outcome"] for r in refused] == ["used"]


def test_the_address_is_never_stored_or_logged(rt, web, run):
    data = picture(11)
    started = _data(_start(rt, run, data))
    token = started["url"].rsplit("/", 1)[1]
    _put(web, started, data)
    _data(_finish(rt, started["upload_id"]))
    with rt.engine.connect() as conn:
        dump = json.dumps(
            [dict(r) for r in conn.execute(select(audit_log)).mappings()], default=str
        )
        stored = [dict(r) for r in conn.execute(select(media_transfer)).mappings()]
    assert token not in dump and token.partition(".")[2] not in dump
    assert all(token not in json.dumps(r, default=str) for r in stored)
    assert stored[0]["token_hash"] == hashlib.sha256(token.encode()).hexdigest()


def test_the_access_log_hides_the_upload_address():
    path = "/vibesynergy/media/ul/eyJ0IjoidWxfeCJ9.ab-_cd"
    assert access_log.redact_path(path) == "/vibesynergy/media/ul/[redacted]"
    assert access_log.redact_path("/vibesynergy/media/dl/abc.d-e") == (
        "/vibesynergy/media/dl/[redacted]"
    )


# --- the checks at finish -----------------------------------------------------------------


def test_a_wrong_checksum_is_refused_and_closes_the_upload(rt, web, run):
    data = picture(12)
    started = _data(_start(rt, run, data, sha256="0" * 64))
    _put(web, started, data)
    bad = _finish(rt, started["upload_id"])
    assert bad.is_error and "SHA-256" in bad.content[0].text
    assert _state(rt, started["upload_id"]).state == "rejected"
    assert not media_access.listing(rt.engine, run)["media"]
    assert not media_upload._part(rt.raw.blobs, started["upload_id"]).exists()
    assert _used(rt) == len(data)  # the bytes that arrived still count
    assert [r["outcome"][:20] for r in _rows(rt, "media.upload.refused")] == [
        "the SHA-256 of the r"
    ]


def test_a_file_of_the_wrong_type_is_refused_by_its_content(rt, web, run):
    text = b"<html>not a picture</html>" * 20
    started = _data(_start(rt, run, text))
    _put(web, started, text)
    bad = _finish(rt, started["upload_id"])
    assert bad.is_error and "not a JPEG, PNG" in bad.content[0].text
    # a PNG that says it is a JPEG
    png = picture(1, fmt="PNG")
    started = _data(_start(rt, run, png))
    _put(web, started, png)
    bad = _finish(rt, started["upload_id"])
    assert bad.is_error and "image/png, not the image/jpeg" in bad.content[0].text
    # magic bytes of a JPEG but not a picture
    junk = b"\xff\xd8\xff" + b"\x00" * 200
    started = _data(_start(rt, run, junk))
    _put(web, started, junk)
    assert _finish(rt, started["upload_id"]).is_error
    assert not media_access.listing(rt.engine, run)["media"]


def test_types_outside_the_allow_list_never_get_an_address(rt, run):
    for mime in ("application/pdf", "image/svg+xml", "text/html", "image/heic", ""):
        bad = _start(rt, run, picture(1), mime=mime)
        assert bad.is_error and "mime must be one of" in bad.content[0].text
    wrong = _start(rt, run, picture(1), kind="video")
    assert wrong.is_error and "is a photo, not a video" in wrong.content[0].text
    assert not _count(rt)


def test_size_and_checksum_must_be_declared_sensibly(rt, run):
    big = _start(rt, run, picture(1), size=workout_media.MAX_BYTES + 1)
    assert big.is_error and "at most 30 MB" in big.content[0].text
    for size in (0, -5):
        assert _start(rt, run, picture(1), size=size).is_error
    assert _start(rt, run, picture(1), sha256="xyz").is_error
    assert not _count(rt)


def test_a_body_beyond_the_declared_size_is_refused(rt, web, run):
    data = picture(13)
    started = _data(_start(rt, run, data))
    over = web.put(_path(started), content=data + b"extra")
    assert over.status_code == 413
    assert _state(rt, started["upload_id"]).offset == 0
    past = web.put(
        _path(started),
        content=b"x" * 10,
        headers={"Content-Range": f"bytes {len(data)}-{len(data) + 9}/{len(data)}"},
    )
    assert past.status_code == 413
    assert _put(web, started, data).json()["complete"] is True


def test_another_connection_cannot_finish_my_upload(rt, web, run):
    data = picture(14)
    started = _data(_start(rt, run, data))
    _put(web, started, data)
    other = _finish(rt, started["upload_id"], client="pat:other")
    assert other.is_error and "no upload" in other.content[0].text
    assert _finish(rt, started["upload_id"]).is_error is False


# --- quota --------------------------------------------------------------------------------


def test_the_daily_quota_stops_a_connection_with_a_clear_message(rt, run, clock):
    one = picture(1)
    assert media_upload.quota_bytes(rt.settings) == 1024 * 1024 * 1024
    small = replace(rt.settings, server={"public_url": BASE, "media_upload_quota_mb": 0.01})
    assert media_upload.quota_bytes(small) == int(0.01 * 1024 * 1024)
    quota = len(one) * 3
    blobs = rt.raw.blobs

    def begin(data, client="pat:agent"):
        return media_upload.start(
            rt.engine, blobs, rt.settings.secrets_dir, BASE, run,
            kind="photo", size=len(data), sha256=hashlib.sha256(data).hexdigest(),
            mime="image/jpeg", caption=None, strip=True,
            client=client, quota=quota,
        )  # fmt: skip

    first = begin(one)
    second = begin(picture(2))
    assert first["state"] == second["state"] == "open"
    with pytest.raises(ValueError) as refused:
        begin(picture(2, size=(1600, 1200)))
    text = str(refused.value)
    assert "upload limit reached" in text and "in 24 hours" in text and "Room comes back" in text
    assert "media_upload_quota_mb" in text
    assert begin(one, client="pat:other")["state"] == "open"  # per connection
    clock.now = START + timedelta(hours=25)
    assert begin(picture(4))["state"] == "open"  # room is back


def test_the_quota_setting_is_checked():
    base = replace(
        __import__("vibesynergy.core.config", fromlist=["x"]).Settings(
            config_path=__import__("pathlib").Path("/tmp/vs-x/config.toml"),
            data_dir=__import__("pathlib").Path("/tmp/vs-x/data"),
        )
    )
    for value in (0, -1, "lots", True):
        with pytest.raises(ConfigError, match="media_upload_quota_mb"):
            _validate(replace(base, server={"media_upload_quota_mb": value}))
    _validate(replace(base, server={"media_upload_quota_mb": 50}))


# --- duplicates ---------------------------------------------------------------------------


def test_the_same_file_is_not_stored_twice(rt, web, run):
    data = picture(15)
    first = _data(_start(rt, run, data))
    _put(web, first, data)
    stored = _data(_finish(rt, first["upload_id"]))
    again = _data(_start(rt, run, data))  # known by its SHA-256
    assert again["state"] == "duplicate" and again["media"]["id"] == stored["media"]["id"]
    assert "url" not in again
    assert _used(rt) == len(data)


def test_the_same_picture_in_another_size_is_merged_at_finish(rt, web, run):
    big = picture(16, size=(800, 600))
    shrunk = io.BytesIO()
    Image.open(io.BytesIO(big)).resize((400, 300)).save(shrunk, "JPEG")
    small = shrunk.getvalue()
    first = _data(_start(rt, run, big))
    _put(web, first, big)
    one = _data(_finish(rt, first["upload_id"]))
    second = _data(_start(rt, run, small))
    assert second["state"] == "open"  # a different file by SHA-256
    _put(web, second, small)
    two = _data(_finish(rt, second["upload_id"]))
    assert two["state"] == "duplicate" and two["media"]["id"] == one["media"]["id"]
    assert len(media_access.listing(rt.engine, run)["media"]) == 1


def test_a_file_the_reader_may_not_see_ends_as_a_duplicate(rt, web, run, monkeypatch):
    data = picture(18)
    first = _data(_start(rt, run, data))
    _put(web, first, data)

    def hidden(engine, media_id):
        raise ValueError(f"no photo or video {media_id!r}")

    monkeypatch.setattr(media_access, "show", hidden)
    monkeypatch.setattr(workout_media, "add", _as_same(workout_media.add))
    for repeated in (False, True):
        found = _data(_finish(rt, first["upload_id"]))
        assert found["media"] is None and found["repeated"] is repeated


def _as_same(add):
    return lambda *args, **kwargs: {**add(*args, **kwargs), "state": "same"}


# --- the place ----------------------------------------------------------------------------


def _stored_original(rt, media_id):
    from vibesynergy.store.schema import media_item

    with rt.engine.connect() as conn:
        sha = conn.execute(
            select(media_item.c.sha256).where(
                (media_item.c.id == media_id) | (media_item.c.public_id == media_id)
            )
        ).scalar()
    return rt.raw.blobs.get(sha)


def test_the_place_is_stripped_from_the_original_when_asked(rt, web, run):
    data = with_location(picture(17))
    assert Image.open(io.BytesIO(data)).getexif().get_ifd(0x8825)
    started = _data(_start(rt, run, data, strip_location=True))
    _put(web, started, data)
    done = _data(_finish(rt, started["upload_id"]))
    assert done["location_stripped_from_original"] is True
    original = _stored_original(rt, done["media"]["id"])
    exif = Image.open(io.BytesIO(original)).getexif()
    assert not exif.get_ifd(0x8825) and 0x8825 not in exif
    assert exif.get(0x0112) == 6  # the rest of the EXIF stays
    assert b"GPS" not in original and original != data
    same = Image.open(io.BytesIO(data)).tobytes()  # the picture was not re-encoded
    assert Image.open(io.BytesIO(original)).tobytes() == same


def test_the_original_is_kept_as_it_came_when_not_asked(rt, web, run):
    data = with_location(picture(18))
    started = _data(_start(rt, run, data, strip_location=False))
    _put(web, started, data)
    done = _data(_finish(rt, started["upload_id"]))
    assert done["location_stripped_from_original"] is False
    original = _stored_original(rt, done["media"]["id"])
    assert original == data
    assert done["media"]["checksum_sha256"] == hashlib.sha256(data).hexdigest()
    # whatever was asked, a download is never the original and has no place
    link = media_access.issue_link(
        rt.engine, rt.settings.secrets_dir, BASE, done["media"]["id"], None, client="pat:agent"
    )
    got = TestClient(create_app(rt, with_mcp=False), base_url=BASE).get(
        link["url"].removeprefix(BASE)
    )
    assert not Image.open(io.BytesIO(got.content)).getexif()


def test_stripping_png_and_webp_keeps_the_picture():
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (53.0, 12.0, 0.0), 3: "E", 4: (5.0, 47.0, 0.0)}
    for fmt, mime in (("PNG", "image/png"), ("WEBP", "image/webp")):
        img = Image.open(io.BytesIO(picture(3, fmt=fmt)))
        out = io.BytesIO()
        img.save(out, fmt, exif=exif.tobytes())
        data = out.getvalue()
        assert Image.open(io.BytesIO(data)).getexif().get_ifd(0x8825)
        clean = media_upload.strip_location(data, mime)
        again = Image.open(io.BytesIO(clean))
        assert not again.getexif().get_ifd(0x8825)
        assert again.tobytes() == Image.open(io.BytesIO(data)).tobytes()


def test_xmp_is_dropped_from_a_jpeg():
    data = picture(1)
    xmp = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta>gps</x:xmpmeta>"
    segment = b"\xff\xe1" + (len(xmp) + 2).to_bytes(2, "big") + xmp
    tagged = data[:2] + segment + data[2:]
    assert b"xmpmeta" in tagged
    clean = media_upload.strip_location(tagged, "image/jpeg")
    assert b"xmpmeta" not in clean and Image.open(io.BytesIO(clean)).size == (640, 480)


# --- housekeeping and audit ---------------------------------------------------------------


def test_cleanup_expires_abandoned_uploads_and_old_rows(rt, web, run, clock):
    data = picture(19)
    started = _data(_start(rt, run, data))
    _put(web, started, data, 0, 99)
    stray = media_upload.directory(rt.raw.blobs) / "ul_stray.part"
    stray.write_bytes(b"x")
    part = media_upload._part(rt.raw.blobs, started["upload_id"])
    first = media_upload.cleanup(rt.engine, rt.raw.blobs)  # the stray file is nobody's
    assert first["expired"] == 0 and first["files"] == 1 and part.exists()
    clock.now = START + timedelta(hours=1)
    found = media_upload.cleanup(rt.engine, rt.raw.blobs)
    assert found["expired"] == 1 and found["files"] == 1
    assert not part.exists() and not stray.exists()
    assert _state(rt, started["upload_id"]).state == "expired"
    clock.now = START + timedelta(days=media_upload.KEEP_DAYS + 1)
    assert media_upload.cleanup(rt.engine, rt.raw.blobs)["rows"] == 1
    assert not _count(rt)


def test_the_scheduler_runs_the_cleanup_daily():
    from vibesynergy.core.config import Settings
    from vibesynergy.sync.scheduler import Scheduler

    calls: list[int] = []

    class Jobs:
        def prune(self, **_):
            return {}

    class Registry:
        def enabled_ids(self):
            return []

    scheduler = Scheduler(
        Settings.__new__(Settings), Registry(), Jobs(),  # type: ignore[arg-type]
        housekeeping=(lambda: calls.append(1),),
    )  # fmt: skip
    scheduler._prune(0.0)
    scheduler._prune(10.0)
    assert calls == [1]


def test_issue_use_finish_and_refusal_are_audited_without_secrets(rt, web, run):
    data = picture(20)
    started = _data(_start(rt, run, data))
    _put(web, started, data, 0, 499)
    _put(web, started, data, 500)
    _data(_finish(rt, started["upload_id"]))
    _put(web, started, data)
    rows = _rows(rt)
    assert [r["action"] for r in rows if r["actor"] == "media_upload"] == [
        "media.upload.issued",
        "media.upload.used",  # once, not per chunk
        "media.upload.finished",
        "media.upload.refused",
    ]
    token = started["url"].rsplit("/", 1)[1]
    assert all(token not in json.dumps(r, default=str) for r in rows)
    issued = rows[0]
    assert issued["scope"] == "media.write" and issued["client_id"] == "pat:agent"
    assert issued["detail"]["size"] == len(data) and issued["detail"]["visibility"] == "private"
    calls = [r for r in _rows(rt, "vibesynergy_media_upload")]
    assert {r["action"] for r in calls} == {
        "vibesynergy_media_upload_start",
        "vibesynergy_media_upload_finish",
    }
    assert all(r["scope"] == "media.write" for r in calls)


# --- a video ------------------------------------------------------------------------------


def test_a_video_upload_strips_the_place_from_the_kept_original(rt, web, run, tmp_path):
    import shutil

    from test_workout_videos import make_video

    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg is not installed")
    data = make_video(tmp_path / "clip.mp4")
    assert b"private" in data and b"loci" in data  # the clip carries a comment and a place
    started = _data(_start(rt, run, data, kind="video", mime="video/mp4"))
    cut = len(data) // 3
    _put(web, started, data, 0, cut - 1)
    _put(web, started, data, cut)
    done = _data(_finish(rt, started["upload_id"]))
    assert done["media"]["kind"] == "video" and done["media"]["mime"] == "video/mp4"
    assert done["media"]["duration_s"]
    original = _stored_original(rt, done["media"]["id"])
    assert b"private" not in original and b"loci" not in original


# --- review fixes -------------------------------------------------------------------------


def _segment(marker: int, body: bytes) -> bytes:
    return b"\xff" + bytes([marker]) + (len(body) + 2).to_bytes(2, "big") + body


def test_a_jpeg_loses_iptc_extended_xmp_comments_mpf_and_trailing_data():
    data = picture(1)
    extras = b"".join(
        [
            _segment(0xED, b"Photoshop 3.0\x008BIM-secret-iptc"),
            _segment(0xE1, b"http://ns.adobe.com/xmp/extension/\x00secret-extended-xmp"),
            _segment(0xFE, b"secret-comment"),
            _segment(0xE2, b"MPF\x00secret-mpf"),
            _segment(0xE2, b"ICC_PROFILE\x00keep-icc"),
        ]
    )
    trailer = b"secret-motion-photo-video"
    assert data.endswith(b"\xff\xd9")
    tagged = data[:2] + extras + data[2:] + trailer
    clean = media_upload.strip_location(tagged, "image/jpeg")
    for secret in (b"secret-iptc", b"secret-extended-xmp", b"secret-comment", b"secret-mpf"):
        assert secret not in clean
    assert b"keep-icc" in clean and clean.endswith(b"\xff\xd9") and trailer not in clean
    assert clean == data[:2] + _segment(0xE2, b"ICC_PROFILE\x00keep-icc") + data[2:]
    assert Image.open(io.BytesIO(clean)).size == (640, 480)


def test_a_gif_loses_xmp_and_comment_blocks_but_keeps_its_frames():
    buffer = io.BytesIO()
    frames = [Image.frombytes("P", (8, 8), bytes(range(i, i + 64))) for i in range(2)]
    frames[0].save(buffer, "GIF", save_all=True, append_images=frames[1:], duration=50, loop=0)
    data = buffer.getvalue()
    at = 13 + (3 * (2 << (data[10] & 7)) if data[10] & 0x80 else 0)
    comment = b"\x21\xfe\x0bsecret-note\x00"
    xmp = b"\x21\xff\x0bXMP DataXMP" + b"\x0csecret-place" + b"\x00"
    tagged = data[:at] + comment + xmp + data[at:]
    clean = media_upload.strip_location(tagged, "image/gif")
    assert b"secret" not in clean and clean.endswith(b"\x3b")
    assert clean == data  # the original GIF had neither: the rest is copied as it came
    again = Image.open(io.BytesIO(clean))
    assert again.n_frames == Image.open(io.BytesIO(data)).n_frames
    with pytest.raises(media_upload.Refused):
        media_upload.strip_location(b"GIF89a\x01\x00\x01\x00\x00\x00\x00\x21", "image/gif")


def _begin(rt, started, first=0, last=None):
    token = started["url"].rsplit("/", 1)[1]
    last = started["size"] - 1 if last is None else last
    return media_upload.begin_chunk(
        rt.engine, rt.raw.blobs, rt.settings.secrets_dir, token,
        f"bytes {first}-{last}/{started['size']}", None,
    )  # fmt: skip


def test_a_chunk_that_finds_the_upload_closed_or_moved_is_not_acknowledged(rt, web, run, clock):
    data = picture(30)
    started = _data(_start(rt, run, data))
    chunk = _begin(rt, started, 0, 99)
    clock.now = START + timedelta(hours=1)
    assert media_upload.cleanup(rt.engine, rt.raw.blobs)["expired"] == 1
    with pytest.raises(media_upload.UploadRefused) as gone:
        media_upload.end_chunk(rt.engine, chunk, 100)
    assert gone.value.status == 410 and _state(rt, started["upload_id"]).offset == 0

    other = _data(_start(rt, run, picture(31)))
    moved = _begin(rt, other, 0, 99)
    with rt.engine.begin() as conn:
        conn.execute(
            media_transfer.update()
            .where(media_transfer.c.id == other["upload_id"])
            .values(offset=500)
        )
    with pytest.raises(media_upload.UploadRefused) as wrong:
        media_upload.end_chunk(rt.engine, moved, 100)
    assert wrong.value.status == 409 and wrong.value.offset == 500
    assert _state(rt, other["upload_id"]).offset == 500


def test_expiring_does_not_unlink_a_part_file_a_chunk_is_writing(rt, web, run, clock):
    data = picture(32)
    started = _data(_start(rt, run, data))
    chunk = _begin(rt, started, 0, 99)
    media_upload._expire(rt.engine, rt.raw.blobs, started["upload_id"])
    assert chunk.path.exists()  # claimed by the chunk
    media_upload.abort_chunk(chunk)
    assert media_upload.cleanup(rt.engine, rt.raw.blobs)["files"] == 1
    assert not chunk.path.exists()


def test_cleanup_rechecks_the_row_under_the_claim(rt, web, run, clock, monkeypatch):
    data = picture(33)
    started = _data(_start(rt, run, data))
    _put(web, started, data, 0, 99)
    part = media_upload._part(rt.raw.blobs, started["upload_id"])
    clock.now = START + timedelta(hours=1)
    real = media_upload._claim

    def claim(transfer_id):
        found = real(transfer_id)
        with rt.engine.begin() as conn:  # the upload was taken up again meanwhile
            conn.execute(
                media_transfer.update()
                .where(media_transfer.c.id == transfer_id)
                .values(state="open", expires_at=clock.now + timedelta(minutes=10))
            )
        return found

    monkeypatch.setattr(media_upload, "_claim", claim)
    assert media_upload.cleanup(rt.engine, rt.raw.blobs)["files"] == 0
    assert part.exists()


def test_a_resumed_start_with_another_declaration_is_refused(rt, run):
    data = picture(34)
    first = _data(_start(rt, run, data, caption="one"))
    for over in ({"caption": "two"}, {"strip_location": False}, {"mime": "image/png"}):
        refused = _start(rt, run, data, **over)
        assert refused.is_error and "already has an open upload" in refused.content[0].text
    same = _data(_start(rt, run, data, caption="one"))
    assert same["resumed"] is True and same["upload_id"] == first["upload_id"]
    assert same["strip_location"] is True


def test_a_connection_has_at_most_ten_uploads_open(rt, run):
    for number in range(40, 50):
        assert _data(_start(rt, run, picture(number)))["state"] == "open"
    eleventh = _start(rt, run, picture(50))
    assert eleventh.is_error and "10 uploads open" in eleventh.content[0].text
    refusals = [r for r in _rows(rt) if r["action"] == "media.upload.refused"]
    assert len(refusals) == 1 and refusals[0]["client_id"] == "pat:agent"
    again = _data(_start(rt, run, picture(40)))  # resuming one that is open still works
    assert again["resumed"] is True
    other = _data(
        _call(rt, "vibesynergy_media_upload_start", _args(run, picture(50)), client="pat:b")
    )
    assert other["state"] == "open"


def _args(activity, data):
    return {
        "activity_id": activity,
        "kind": "photo",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "mime": "image/jpeg",
    }


def test_a_chunk_streaming_past_the_hard_cap_is_cut_off_and_activity_extends(rt, run, clock):
    data = picture(35)
    started = _data(_start(rt, run, data))
    chunk = _begin(rt, started, 0, 99)

    def expires():
        with rt.engine.connect() as conn:
            return media_upload._aware(
                conn.execute(
                    select(media_transfer.c.expires_at).where(
                        media_transfer.c.id == started["upload_id"]
                    )
                ).scalar_one()
            )

    assert expires() == START + timedelta(seconds=media_upload.TTL_S)
    clock.now = START + timedelta(minutes=10)
    media_upload.check_chunk(rt.engine, chunk)  # bytes still arriving: the window moves on
    assert expires() == START + timedelta(minutes=25)
    clock.now = START + timedelta(minutes=10, seconds=5)
    media_upload.check_chunk(rt.engine, chunk)  # throttled: nothing to write
    assert expires() == START + timedelta(minutes=25)
    clock.now = START + timedelta(seconds=media_upload.HARD_TTL_S + 1)
    with pytest.raises(media_upload.UploadRefused) as late:
        media_upload.check_chunk(rt.engine, chunk)
    assert late.value.status == 410
    with pytest.raises(media_upload.UploadRefused):
        media_upload.end_chunk(rt.engine, chunk, 100)


def test_the_quota_counts_the_bytes_that_arrived_of_an_abandoned_upload(rt, web, run, clock):
    data = picture(36)
    started = _data(_start(rt, run, data))
    assert _used(rt) == len(data)  # declared size while open
    _put(web, started, data, 0, 99)
    clock.now = START + timedelta(hours=1)
    media_upload.cleanup(rt.engine, rt.raw.blobs)
    assert _state(rt, started["upload_id"]).state == "expired"
    assert _used(rt) == 100  # what arrived, not the declared size and not nothing
    empty = _data(_start(rt, run, picture(37)))
    clock.now = START + timedelta(hours=2)
    media_upload.cleanup(rt.engine, rt.raw.blobs)
    assert _state(rt, empty["upload_id"]).state == "expired" and _used(rt) == 100


def test_a_long_client_id_is_cut_once_and_used_everywhere(rt, run):
    long = "pat:" + "x" * 120
    data = picture(38)
    blobs = rt.raw.blobs

    def begin():
        return media_upload.start(
            rt.engine, blobs, rt.settings.secrets_dir, BASE, run,
            kind="photo", size=len(data), sha256=hashlib.sha256(data).hexdigest(),
            mime="image/jpeg", caption=None, strip=True, client=long,
        )  # fmt: skip

    first = begin()
    second = begin()
    assert second["resumed"] is True and second["upload_id"] == first["upload_id"]
    with rt.engine.connect() as conn:
        stored = conn.execute(select(media_transfer.c.client)).scalars().all()
        assert stored == [long[:80]]
        assert media_upload._used(conn, long[:80], START - timedelta(days=1))[0] == len(data)
