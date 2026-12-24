"""Read-only access to an activity's photos and videos for MCP agents (#624).

Two parts: the metadata the store has (``listing``, ``show``), and a download that never
carries bytes through MCP. ``issue_link`` hands out a one-time, short-lived signed address
on the host the agent already reaches; ``redeem_link`` checks it and serves the file.

**What is served.** The same derivative the share links serve (``query.workout_media``): a
photo as JPEG at ``display`` or ``thumb`` size, a video as the playable MP4 without the
file's metadata (its poster frame as the same JPEG sizes). Both are made without the
camera's metadata, so the place a photo was taken (EXIF GPS) is never in a download. The
original file is never served here. A hidden (removed) item is not listed and has no link.

**Visibility** (``media_item.visibility``, #624). An MCP agent with the ``media.read`` right
sees every item that is not hidden, whatever its visibility (private, share or
public_candidate): the right is the athlete's own explicit grant, and the item's
``visibility`` is part of what is listed, so the agent can tell what is meant for others. A
download link serves a private item to that agent too. Share links are stricter (see
``query.workout_media``): they never show or serve a private item. The ``id`` listed is the
item's opaque ``med_`` alias; the older id is accepted wherever an id is asked.

**The link.** ``<payload>.<mac>``: the payload is URL-safe base64 JSON ``{m: media id, s:
size, x: expiry (epoch seconds), n: random nonce, c: the connection that asked}``; the mac
is HMAC-SHA256 over the payload with a random install key kept in the secret store (never
in the database, never sent). It lives ``LINK_TTL_S`` seconds. The first successful use
writes an audit row keyed by the nonce's hash; a later use finds it and is refused. A link
that failed to resolve a file (a video still being prepared) is not used up. The check and
the write happen under one lock, so two parallel requests cannot both succeed; the
single-use record survives a restart because it is the audit row, not memory. The token
itself is never stored or logged.

**One server process.** Single use rests on a process-local lock around the check and the
audit write. That holds while the server runs as one process (as the deploy does); running
several workers would need a database-level guard instead.

A refusal of one link is written to the audit log once (the first); later refusals of the
same link only go to the log, so repeated requests cannot grow the table.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, or_, select

from vibesynergy.core.secrets import SecretStore
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import workout_media
from vibesynergy.store.blobs import BlobStore
from vibesynergy.store.schema import audit_log, media_change, media_item

log = logging.getLogger(__name__)

LINK_TTL_S = 300
LINK_PATH = "/vibesynergy/media/dl/"
SIZES: tuple[str, ...] = ("display", "thumb", "video")
KEY_DOC = "media_link"
_ACTOR = "media_link"
_USED = "media.link.used"
_REFUSED = "media.link.refused"
_ISSUED = "media.link.issued"
_use_lock = threading.Lock()


class LinkRefused(Exception):
    """The download address is not valid. ``reason`` is for the audit row, never the caller;
    ``status`` is what the caller sees (404 for anything that is not a genuine link, 410 for
    a genuine one that expired or was used)."""

    def __init__(self, reason: str, status: int = 404) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


class NotReady(Exception):
    """The video's playable copy is being prepared; ask again in a moment."""


# --- metadata -----------------------------------------------------------------------------


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _item(row: dict[str, Any], places: list[str], activity_id: str) -> dict[str, Any]:
    return {
        "id": row["public_id"] or row["id"],
        "activity_id": activity_id,
        "visibility": row["visibility"],
        "kind": row["kind"],
        "caption": row["caption"],
        "width": row["width"],
        "height": row["height"],
        "duration_s": row["duration_s"],
        # The original's type, size and SHA-256; a download is a derivative (see "download").
        "mime": row["content_type"],
        "size_bytes": row["size"],
        "checksum_sha256": row["sha256"],
        # Where it came from first, then every other place that had the same one.
        "origin": {"source": row["source"], "also_from": places[1:]},
        "created": _iso(row["added_at"]),
        "taken_at": _iso(row["taken_at"]),
        "download": {
            "sizes": list(_sizes(row["kind"])),
            "mime": {"display": "image/jpeg", "thumb": "image/jpeg", "video": "video/mp4"},
        },
    }


def _sizes(kind: str) -> tuple[str, ...]:
    return SIZES if kind == "video" else SIZES[:2]


def _places(conn, rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    places = {r["id"]: [r["source"]] for r in rows}
    merged = conn.execute(
        select(media_change.c.media_id, media_change.c.source)
        .where(media_change.c.media_id.in_(list(places)), media_change.c.action == "merged")
        .order_by(media_change.c.id)
    ).all()
    for media_id, source in merged:
        if source not in places[media_id]:
            places[media_id].append(source)
    return places


def listing(engine: Engine, activity_id: str) -> dict[str, Any]:
    """The activity's visible photos and videos, oldest first, with their metadata."""
    group, keys = workout_media._group(engine, activity_id)
    with engine.connect() as conn:
        rows = [r for r in workout_media._rows(conn, keys) if r["removed_at"] is None]
        places = _places(conn, rows)
    return {"activity_id": group, "media": [_item(r, places[r["id"]], group) for r in rows]}


def show(engine: Engine, media_id: str) -> dict[str, Any]:
    """One visible item's metadata."""
    row = _row(engine, media_id)
    with engine.connect() as conn:
        places = _places(conn, [row])
    return _item(row, places[row["id"]], row["group_id"])


def _row(engine: Engine, media_id: str) -> dict[str, Any]:
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(media_item).where(
                    or_(media_item.c.id == media_id, media_item.c.public_id == media_id)
                )
            )
            .mappings()
            .first()
        )
    if row is None or row["removed_at"] is not None:
        raise ValueError(f"no photo or video {media_id!r} (see vibesynergy_media_list)")
    return dict(row)


# --- changes over MCP (media.write, media.delete) ------------------------------------------


def _any_row(engine: Engine, media_id: str) -> dict[str, Any]:
    """An item by id or alias, hidden or not (a hidden one can be restored)."""
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(media_item).where(
                    or_(media_item.c.id == media_id, media_item.c.public_id == media_id)
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise ValueError(f"no photo or video {media_id!r} (see vibesynergy_media_list)")
    return dict(row)


def _answer(engine: Engine, row: dict[str, Any], state: str, **extra: Any) -> dict[str, Any]:
    with engine.connect() as conn:
        fresh = (
            conn.execute(select(media_item).where(media_item.c.id == row["id"])).mappings().one()
        )
        places = _places(conn, [dict(fresh)])
    item = _item(dict(fresh), places[row["id"]], row["group_id"])
    return {"state": state, "hidden": fresh["removed_at"] is not None, **item, **extra}


def update(
    engine: Engine,
    media_id: str,
    *,
    caption: str | None,
    visibility: str | None,
    author: str | None,
) -> dict[str, Any]:
    """Change the caption and/or visibility of one visible item; read back what is stored.
    The old values stay in ``media_change`` (the portal can undo them)."""
    row = _row(engine, media_id)
    if caption is None and visibility is None:
        raise ValueError("give a caption and/or a visibility to change")
    change = workout_media.edit(
        engine,
        row["group_id"],
        row["id"],
        caption=caption,
        visibility=visibility,
        author=author,
    )
    return _answer(engine, row, "unchanged" if change is None else "updated", change=change)


def hide(engine: Engine, media_id: str, *, author: str | None) -> dict[str, Any]:
    """Hide one item in VibeSynergy. It stays on Strava and Garmin, nothing is deleted, and
    ``restore`` brings it back. Asking again for a hidden item changes nothing."""
    row = _any_row(engine, media_id)
    was_hidden = row["removed_at"] is not None
    workout_media.remove(engine, row["group_id"], row["id"], author=author)
    return _answer(engine, row, "already_hidden" if was_hidden else "hidden")


def restore(engine: Engine, media_id: str, *, author: str | None) -> dict[str, Any]:
    """Show a hidden item again."""
    row = _any_row(engine, media_id)
    was_hidden = row["removed_at"] is not None
    try:
        workout_media.restore(engine, row["group_id"], row["id"], author=author)
    except workout_media.TooMany as exc:
        raise ValueError(str(exc)) from exc
    return _answer(engine, row, "restored" if was_hidden else "already_visible")


# --- the link -----------------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _key(secrets_dir: Path) -> bytes:
    """The install's link key: random, made on first use, kept in the secret store."""
    store = SecretStore(secrets_dir, "mcp")
    with store.lock(KEY_DOC):
        found = store.get(KEY_DOC)
        if not (isinstance(found, dict) and isinstance(found.get("key"), str)):
            found = {"key": secrets.token_hex(32)}
            store.set(KEY_DOC, found)
    return bytes.fromhex(found["key"])


def _mac(key: bytes, payload: str) -> str:
    return _b64(hmac.new(key, payload.encode(), hashlib.sha256).digest())


def _nonce_id(nonce: str) -> str:
    return hashlib.sha256(nonce.encode()).hexdigest()[:32]


def _audit(
    engine: Engine, action: str, *, target: str, outcome: str, client: str, **detail
) -> None:
    with engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor=_ACTOR,
                action=action,
                detail=detail,
                client_id=client,
                scope="media.read",
                target=target,
                outcome=outcome[:300],
            )
        )


def issue_link(
    engine: Engine,
    secrets_dir: Path,
    base_url: str,
    media_id: str,
    size: str | None,
    *,
    client: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """A one-time download address for one visible item; ``size`` defaults to ``video`` for a
    video and ``display`` for a photo."""
    row = _row(engine, media_id)
    size = size or ("video" if row["kind"] == "video" else "display")
    if size not in _sizes(row["kind"]):
        raise ValueError(
            f"size must be one of {', '.join(_sizes(row['kind']))} for a {row['kind']}"
        )
    now = now or utc_now()
    expires = now + timedelta(seconds=LINK_TTL_S)
    nonce = secrets.token_urlsafe(16)
    payload = _b64(
        json.dumps(
            {
                "m": row["id"],
                "s": size,
                "x": int(expires.timestamp()),
                "n": nonce,
                "c": client[:80],
            },
            separators=(",", ":"),
        ).encode()
    )
    token = f"{payload}.{_mac(_key(secrets_dir), payload)}"
    _audit(
        engine,
        _ISSUED,
        target=row["public_id"] or row["id"],
        outcome="ok",
        client=client,
        size=size,
        nonce=_nonce_id(nonce),
    )
    sha = {"thumb": "thumb_sha256", "display": "display_sha256", "video": "stream_sha256"}[size]
    return {
        "url": f"{base_url.rstrip('/')}{LINK_PATH}{token}",
        "media_id": row["public_id"] or row["id"],
        "size": size,
        "mime": "video/mp4" if size == "video" else "image/jpeg",
        # Of the bytes the address serves (a derivative without the camera's metadata).
        "sha256": row[sha],
        "expires_at": _iso(expires),
        "expires_in_s": LINK_TTL_S,
        "single_use": True,
        "note": (
            "Fetch the file once with a plain GET, before it expires. The file has no camera "
            "metadata (no location); the original is never served."
        ),
    }


@dataclass(frozen=True)
class Download:
    path: Path | None
    data: bytes | None
    media_type: str
    filename: str
    media_id: str
    nonce: str
    client: str
    size: str


def _parse(secrets_dir: Path, token: str, now: datetime) -> dict[str, Any]:
    payload, dot, mac = token.partition(".")
    if not dot or len(token) > 1024:
        raise LinkRefused("malformed")
    try:
        mac_bytes = mac.encode("ascii")
    except UnicodeEncodeError:
        raise LinkRefused("malformed") from None
    if not hmac.compare_digest(_mac(_key(secrets_dir), payload).encode("ascii"), mac_bytes):
        raise LinkRefused("bad signature")
    try:
        data = json.loads(_unb64(payload))
        valid = (
            isinstance(data["m"], str)
            and data["s"] in SIZES
            and type(data["x"]) is int
            and isinstance(data["n"], str)
            and isinstance(data["c"], str)
        )
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise LinkRefused("malformed") from None
    if not valid:
        raise LinkRefused("malformed")
    if now.timestamp() >= data["x"]:
        raise LinkRefused("expired", 410)
    return data


def _was_used(engine: Engine, nonce: str) -> bool:
    with engine.connect() as conn:
        return (
            conn.execute(
                select(audit_log.c.id)
                .where(audit_log.c.action == _USED, audit_log.c.target == _nonce_id(nonce))
                .limit(1)
            ).first()
            is not None
        )


def _resolve(engine: Engine, blobs: BlobStore, media_id: str, size: str) -> tuple[Any, str, str]:
    """(path or bytes, media type, file extension); nothing is consumed here."""
    try:
        if size == "video":
            try:
                return (
                    workout_media.video_file(engine, blobs, media_id, shared=True, private_ok=True),
                    "video/mp4",
                    "mp4",
                )
            except workout_media.NotReady as exc:
                raise NotReady(str(exc)) from exc
        return (
            workout_media.file(engine, blobs, media_id, size, shared=True, private_ok=True),
            "image/jpeg",
            "jpg",
        )
    except (LookupError, FileNotFoundError):
        raise LinkRefused("item gone", 404) from None


def picture(engine: Engine, blobs: BlobStore, media_id: str) -> bytes | None:
    """The JPEG of one visible photo, or a video's poster frame, as the built-in AI coach sees
    it: the same copy a download serves, without the camera's data. None when there is none."""
    try:
        found, _, _ = _resolve(engine, blobs, _row(engine, media_id)["id"], "display")
    except (LinkRefused, NotReady):
        return None
    return found.read_bytes() if isinstance(found, Path) else found


def redeem_link(
    engine: Engine,
    blobs: BlobStore,
    secrets_dir: Path,
    token: str,
    *,
    now: datetime | None = None,
) -> Download:
    """Check the address and use it up. Raises ``LinkRefused`` (answer 404 or 410) or
    ``NotReady`` (answer 503; the link stays valid). Every use and every refusal of a genuine
    (signed) address is written to the audit log, never the token."""
    now = now or utc_now()
    try:
        data = _parse(secrets_dir, token, now)
    except LinkRefused as exc:
        if exc.reason == "expired":
            _refused(engine, token, exc.reason)
        else:  # an unsigned guess: logged, not stored (anyone can send these)
            log.info("media link refused: %s", exc.reason)
        raise
    media_id, size, nonce, client = data["m"], data["s"], data["n"], data["c"]
    with _use_lock:
        if _was_used(engine, nonce):
            _refuse(engine, media_id, "used", client, nonce)
            raise LinkRefused("used", 410)
        try:
            found, media_type, ext = _resolve(engine, blobs, media_id, size)
        except LinkRefused as exc:
            _refuse(engine, media_id, exc.reason, client, nonce)
            raise
        _audit(
            engine,
            _USED,
            target=_nonce_id(nonce),
            outcome="ok",
            client=client,
            media_id=media_id,
            size=size,
        )
    return Download(
        path=found if isinstance(found, Path) else None,
        data=found if isinstance(found, bytes) else None,
        media_type=media_type,
        filename=f"{media_id}-{size}.{ext}",
        media_id=media_id,
        nonce=nonce,
        client=client,
        size=size,
    )


def _refuse(engine: Engine, media_id: str, reason: str, client: str, nonce: str) -> None:
    """Audit a refusal of a genuine link once per nonce; later ones only go to the log."""
    nid = _nonce_id(nonce)
    with engine.connect() as conn:
        # One item, one audit id: the alias, as when the link was issued.
        alias = conn.execute(
            select(media_item.c.public_id).where(media_item.c.id == media_id)
        ).scalar()
        media_id = alias or media_id
        rows = conn.execute(
            select(audit_log.c.detail).where(
                audit_log.c.action == _REFUSED, audit_log.c.target == media_id
            )
        ).scalars()
        seen = any(isinstance(d, dict) and d.get("nonce") == nid for d in rows)
    if seen:
        log.info("media link refused again: %s", reason)
        return
    _audit(engine, _REFUSED, target=media_id, outcome=reason, client=client, nonce=nid)


def _refused(engine: Engine, token: str, reason: str) -> None:
    """An expired but genuine link: say which media it was for (the signature held)."""
    try:
        payload = token.partition(".")[0]
        data = json.loads(_unb64(payload))
        _refuse(
            engine,
            str(data.get("m", ""))[:80],
            reason,
            str(data.get("c", ""))[:80],
            str(data.get("n", "")),
        )
    except Exception:
        log.exception("could not write the media link audit row")
