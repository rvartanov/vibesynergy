"""Upload of a photo or video by an MCP agent, without bytes in MCP (#624, media PR 3).

Three steps. ``start`` (tool ``vibesynergy_media_upload_start``) checks what is declared up
front (activity, kind, type, size, SHA-256, visibility, whether the place is stripped) and
returns a one-time HTTPS address on the host the agent already reaches, under
``/vibesynergy/media/ul/``. The agent sends the file there in chunks with ``PUT`` and a
``Content-Range`` header (``HEAD`` or ``GET`` on the same address says how far the server
is, so an interrupted upload resumes). ``finish`` (tool ``vibesynergy_media_upload_finish``)
checks the size and SHA-256, the type by the file's own first bytes, strips the place when
asked, stores the file through ``query.workout_media`` (the pipeline the portal's upload and
the Strava and Garmin pull use) and reads back what was stored.

**The address.** ``<payload>.<mac>``: the payload is URL-safe base64 JSON ``{t: transfer id}``;
the mac is HMAC-SHA256 over ``ul:`` and the payload with the same random install key the
download addresses use (``query.media_access``; the prefix keeps one kind from being passed
for the other). The row in ``media_transfer`` keeps only the SHA-256 of the address, never
the address. It is bound to one upload and dies with it: it works for chunks until
``finish`` stores the file (then it is refused, 410), and it lives ``TTL_S`` seconds from the
last accepted chunk, at most ``HARD_TTL_S`` in all. Asking to start the same upload again
(same connection, activity, size and SHA-256) while it is open gives the same address back
with how far it is, so a lost address does not lose the part that arrived; a different caption,
type or ``strip_location`` is refused (finish it or let it expire first). A connection may have
``MAX_OPEN`` (10) uploads open at once. An upload always starts as private: the athlete changes
the visibility in the portal.

**Checks.** The declared type must be on the allow-list (``ALLOWED``) and the file's first
bytes must say the same (a file is never trusted by its name or its ``Content-Type``).
Photos are at most ``workout_media.MAX_BYTES``, videos ``MAX_VIDEO_BYTES``; a body that runs
past the declared size is refused. A file that is already in the workout (the same SHA-256, or
for a photo the same picture) is not stored twice: ``start`` answers with the existing item
and no address when the declared SHA-256 is already there, ``finish`` merges like every other
add. A video needs ffmpeg.

**The place.** The stored copies the portal and share links show never hold it. With
``strip_location`` (the default) the original that is kept is also stripped of the camera's
position, XMP (also its extended parts), IPTC, comments and anything after the end of a JPEG
(a Motion Photo's video, secondary pictures), or a GIF's XMP and comment blocks (losslessly: the
picture's bytes are not re-encoded; a video is remuxed without its metadata); without it the
original is kept as it came, for the athlete's own archive, and is still never served to an
agent or a share link.

**Quota.** One connection may start at most ``DEFAULT_QUOTA_MB`` (1024) MB of uploads in any 24
hours (``[server] media_upload_quota_mb``); the size declared at ``start`` counts while the
upload is open or finished, for one that was refused, expired or abandoned the bytes that had
actually arrived. The refusal says how much is used and when
room comes back.

**Audit.** ``media.upload.issued``, ``media.upload.used`` (the first accepted chunk),
``media.upload.finished`` and ``media.upload.refused`` rows with the upload id, the client,
sizes and a reason; never the address. A genuine address refused again and again writes one
refusal row (the first); guesses with a wrong signature only go to the log. The access log
hides the address (``api.access_log``).

**Housekeeping.** ``cleanup`` (the scheduler's daily prune, and every ``start``) expires open
transfers that were not continued, removes their part files and files nobody owns, and drops
finished rows after ``KEEP_DAYS``.

**One server process.** A chunk and ``finish`` of one transfer exclude each other through a
process-local set, as the one-time download does.
"""

from __future__ import annotations

import binascii
import hashlib
import hmac
import json
import logging
import re
import struct
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select, update

from vibesynergy.core.ids import new_id
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import media_access, video, workout_media
from vibesynergy.store.blobs import BlobStore, file_sha256
from vibesynergy.store.schema import audit_log, media_transfer

log = logging.getLogger(__name__)

UPLOAD_PATH = "/vibesynergy/media/ul/"
TTL_S = 15 * 60
HARD_TTL_S = 2 * 3600
KEEP_DAYS = 7
DEFAULT_QUOTA_MB = 1024
MAX_OPEN = 10
CLIENT_MAX = 80
TOUCH_S = 30
QUOTA_WINDOW = timedelta(hours=24)
CHUNK_HINT = 8 * 1024 * 1024
MAX_CHUNK = 64 * 1024 * 1024
KINDS: tuple[str, ...] = workout_media.KINDS
# Declared type -> kind. Anything else is refused whatever the file's name says.
ALLOWED: dict[str, str] = {
    "image/jpeg": "photo",
    "image/png": "photo",
    "image/webp": "photo",
    "image/gif": "photo",
    "video/mp4": "video",
    "video/quicktime": "video",
}
_ACTOR = "media_upload"
_ISSUED = "media.upload.issued"
_USED = "media.upload.used"
_FINISHED = "media.upload.finished"
_REFUSED = "media.upload.refused"
_SCOPE = "media.write"
_busy: set[str] = set()
_busy_lock = threading.Lock()
_audit_lock = threading.Lock()
_SHA = re.compile(r"[0-9a-f]{64}")


class UploadRefused(Exception):
    """The address or the chunk is not acceptable. ``reason`` is for the audit row; ``status``
    and ``offset`` are what the sender sees (404 for anything that is not a genuine address,
    410 for one that expired or was used, 409 for a chunk at the wrong place, 413 too large)."""

    def __init__(self, reason: str, status: int = 404, offset: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.offset = offset


class Refused(ValueError):
    """``finish`` refused the file; the message is for the agent."""


# --- small helpers ------------------------------------------------------------------------


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=utc_now().tzinfo)


def _mb(size: int) -> str:
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def directory(blobs: BlobStore) -> Path:
    """Where the parts of unfinished uploads are kept: next to the blob store."""
    return blobs.root.parent / "uploads"


def _part(blobs: BlobStore, transfer_id: str) -> Path:
    return directory(blobs) / f"{transfer_id}.part"


def _unpart(blobs: BlobStore, transfer_id: str) -> None:
    _part(blobs, transfer_id).unlink(missing_ok=True)


def _claim(transfer_id: str) -> bool:
    with _busy_lock:
        if transfer_id in _busy:
            return False
        _busy.add(transfer_id)
        return True


def _release(transfer_id: str) -> None:
    with _busy_lock:
        _busy.discard(transfer_id)


def quota_bytes(settings: Any) -> int:
    """The per-connection allowance in bytes: ``[server] media_upload_quota_mb``."""
    server = getattr(settings, "server", None) or {}
    try:
        mb = float(server.get("media_upload_quota_mb", DEFAULT_QUOTA_MB))
    except (TypeError, ValueError):
        mb = DEFAULT_QUOTA_MB
    return int((mb if mb > 0 else DEFAULT_QUOTA_MB) * 1024 * 1024)


def sniff(head: bytes) -> tuple[str, str] | None:
    """(kind, type) of a file by its first bytes, or ``None`` when it is not on the allow-list."""
    if head[:3] == b"\xff\xd8\xff":
        return "photo", "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "photo", "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "photo", "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "photo", "image/webp"
    if video.looks_like_video(head):
        return "video", ("video/quicktime" if head[8:12] == b"qt  " else "video/mp4")
    return None


# --- stripping the place -------------------------------------------------------------------

_GPS_IFD = 0x8825
_XMP_JPEG = b"http://ns.adobe.com/xap/1.0/\x00"
_XMP_EXTENDED = b"http://ns.adobe.com/xmp/extension/\x00"
_MPF = b"MPF\x00"


def _jpeg_segment(marker: int, body: bytes, strip_exif: Any) -> bytes | None:
    """The segment to keep for one marker segment (``None`` drops it). Dropped: the XMP block
    and its extended parts, IPTC (APP13), comments, the multi-picture index (APP2 ``MPF``) and
    the GPS part of the EXIF block."""
    if marker == 0xE1:
        if body.startswith(b"Exif\x00\x00"):
            rebuilt = strip_exif(body)
            if rebuilt is None or len(rebuilt) + 2 > 0xFFFF:
                return None
            return b"\xff\xe1" + struct.pack(">H", len(rebuilt) + 2) + rebuilt
        if body.startswith((_XMP_JPEG, _XMP_EXTENDED)):
            return None
    if marker == 0xED or marker == 0xFE:  # IPTC (APP13), comment
        return None
    if marker == 0xE2 and body.startswith(_MPF):
        return None
    return b"\xff" + bytes([marker]) + struct.pack(">H", len(body) + 2) + body


def _strip_jpeg(data: bytes) -> bytes:
    """The JPEG without its position, XMP, IPTC, comments and anything after the last picture
    (a Motion Photo's video, the secondary pictures of a multi-picture file), copying the
    picture's own bytes as they are."""
    from PIL import Image

    if data[:2] != b"\xff\xd8":
        raise Refused("the file is not a readable JPEG")

    def strip_exif(body: bytes) -> bytes | None:
        exif = Image.Exif()
        try:
            exif.load(body)
            if _GPS_IFD not in exif:
                return body
            del exif[_GPS_IFD]
            return b"Exif\x00\x00" + exif.tobytes()
        except Exception:  # a block that cannot be read cannot be shown clean: drop it
            return None

    out = bytearray(data[:2])
    pos = 2
    size = len(data)
    while pos + 2 <= size:
        if data[pos] != 0xFF:
            raise Refused("the JPEG is damaged")
        marker = data[pos + 1]
        if marker == 0xFF:  # fill byte
            pos += 1
            continue
        if marker == 0xD9:  # end of the picture: whatever follows is not part of it
            out += b"\xff\xd9"
            return bytes(out)
        if 0xD0 <= marker <= 0xD8 or marker == 0x01:  # markers without a length
            out += data[pos : pos + 2]
            pos += 2
            continue
        if pos + 4 > size:
            raise Refused("the JPEG is damaged")
        (length,) = struct.unpack(">H", data[pos + 2 : pos + 4])
        if length < 2 or pos + 2 + length > size:
            raise Refused("the JPEG is damaged")
        kept = _jpeg_segment(marker, data[pos + 4 : pos + 2 + length], strip_exif)
        if kept is not None:
            out += kept
        pos += 2 + length
        if marker == 0xDA:  # entropy-coded data up to the next real marker, copied as it is
            end = pos
            while end + 1 < size:
                if (
                    data[end] == 0xFF
                    and data[end + 1] not in (0x00, 0xFF)
                    and not (0xD0 <= data[end + 1] <= 0xD7)
                ):
                    break
                end += 1
            else:
                end = size
            out += data[pos:end]
            pos = end
    return bytes(out)


def _strip_gif(data: bytes) -> bytes:
    """The GIF without comment extensions and XMP application extensions (and anything after
    the trailer); frames and timing are copied as they are."""
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 13:
        raise Refused("the file is not a readable GIF")
    size = len(data)

    def table(flags: int) -> int:
        return 3 * (2 << (flags & 7)) if flags & 0x80 else 0

    def sub_blocks(at: int) -> int:
        while True:
            if at >= size:
                raise Refused("the GIF is damaged")
            step = data[at]
            at += 1 + step
            if step == 0:
                return at

    pos = 13 + table(data[10])
    out = bytearray(data[:pos])
    while pos < size:
        mark = data[pos]
        if mark == 0x3B:
            out.append(0x3B)
            return bytes(out)
        if mark == 0x21:
            if pos + 2 > size:
                raise Refused("the GIF is damaged")
            end = sub_blocks(pos + 2)
            label = data[pos + 1]
            xmp = label == 0xFF and data[pos + 3 : pos + 14].startswith(b"XMP Data")
            if label != 0xFE and not xmp:  # not a comment, not the XMP block
                out += data[pos:end]
            pos = end
        elif mark == 0x2C:
            if pos + 10 > size:
                raise Refused("the GIF is damaged")
            end = pos + 10 + table(data[pos + 9])
            end = sub_blocks(end + 1)
            out += data[pos:end]
            pos = end
        else:
            raise Refused("the GIF is damaged")
    return bytes(out)


def _strip_png(data: bytes) -> bytes:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise Refused("the file is not a readable PNG")
    out = bytearray(data[:8])
    pos = 8
    while pos + 12 <= len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        chunk = data[pos : pos + 12 + length]
        keyword = data[pos + 8 : pos + 8 + min(length, 40)]
        drop = kind == b"eXIf" or (
            kind in (b"iTXt", b"tEXt", b"zTXt")
            and (keyword.startswith(b"XML:com.adobe.xmp") or keyword.startswith(b"Raw profile"))
        )
        if not drop:
            out += chunk
        pos += 12 + length
    return bytes(out)


def _strip_webp(data: bytes) -> bytes:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise Refused("the file is not a readable WebP")
    chunks: list[bytes] = []
    pos = 12
    while pos + 8 <= len(data):
        tag = data[pos : pos + 4]
        (length,) = struct.unpack("<I", data[pos + 4 : pos + 8])
        end = pos + 8 + length + (length & 1)
        chunk = data[pos:end]
        if tag == b"VP8X" and length >= 10:
            flags = chunk[8] & ~(0x08 | 0x04)  # no EXIF, no XMP
            chunk = chunk[:8] + bytes([flags]) + chunk[9:]
        if tag not in (b"EXIF", b"XMP "):
            chunks.append(chunk)
        pos = end
    body = b"WEBP" + b"".join(chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def strip_location(data: bytes, mime: str) -> bytes:
    """A photo without the camera's position (EXIF GPS), XMP, IPTC and comments, otherwise the
    same bytes: the picture is not re-encoded. A JPEG also loses what follows its end (a Motion
    Photo's video, secondary pictures). ``Refused`` for a damaged file."""
    if mime == "image/jpeg":
        return _strip_jpeg(data)
    if mime == "image/png":
        return _strip_png(data)
    if mime == "image/webp":
        return _strip_webp(data)
    if mime == "image/gif":
        return _strip_gif(data)
    return data


# --- the address --------------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return media_access._b64(data)


def _mac(secrets_dir: Path, payload: str) -> str:
    return media_access._mac(media_access._key(secrets_dir), f"ul:{payload}")


def _token(secrets_dir: Path, transfer_id: str) -> str:
    payload = _b64(json.dumps({"t": transfer_id}, separators=(",", ":")).encode())
    return f"{payload}.{_mac(secrets_dir, payload)}"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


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
                scope=_SCOPE,
                target=target,
                outcome=outcome[:300],
            )
        )


def _once(engine: Engine, action: str, target: str) -> bool:
    """Whether a row of this action for this upload is already written."""
    with engine.connect() as conn:
        return (
            conn.execute(
                select(audit_log.c.id)
                .where(audit_log.c.action == action, audit_log.c.target == target)
                .limit(1)
            ).first()
            is not None
        )


def _refuse(engine: Engine, transfer_id: str, reason: str, client: str) -> None:
    """Audit the refusal of a genuine address once per upload; later ones only go to the log."""
    with _audit_lock:
        if _once(engine, _REFUSED, transfer_id):
            log.info("media upload refused again: %s", reason)
            return
        _audit(engine, _REFUSED, target=transfer_id, outcome=reason, client=client)


# --- starting -----------------------------------------------------------------------------


def _row(conn, transfer_id: str) -> dict[str, Any] | None:
    found = (
        conn.execute(select(media_transfer).where(media_transfer.c.id == transfer_id))
        .mappings()
        .first()
    )
    return dict(found) if found else None


def _view(row: dict[str, Any], url: str | None = None) -> dict[str, Any]:
    out = {
        "upload_id": row["id"],
        "state": row["state"],
        "size": row["size"],
        "offset": row["offset"],
        "expires_at": _iso(_aware(row["expires_at"])),
    }
    if url:
        out["url"] = url
    return out


def _used(conn, client: str, since: datetime) -> tuple[int, datetime | None]:
    """Bytes counted against the quota: the declared size of an open or finished upload, the
    bytes that actually arrived of a refused, expired or abandoned one."""
    rows = conn.execute(
        select(
            media_transfer.c.size,
            media_transfer.c.offset,
            media_transfer.c.state,
            media_transfer.c.created_at,
        )
        .where(media_transfer.c.client == client, media_transfer.c.created_at > since)
        .order_by(media_transfer.c.created_at)
    ).all()
    counted = [
        (r.size if r.state in ("open", "complete") else min(r.offset, r.size), r.created_at)
        for r in rows
    ]
    counted = [c for c in counted if c[0] > 0]
    return sum(c[0] for c in counted), (_aware(counted[0][1]) if counted else None)


class _TooManyOpen(ValueError):
    pass


def start(
    engine: Engine,
    blobs: BlobStore,
    secrets_dir: Path,
    base_url: str,
    activity_id: str,
    **declared: Any,
) -> dict[str, Any]:
    """Check the declaration and hand out the upload address (see the module doc). An upload
    always starts as private; the athlete changes the visibility in the portal. Keywords:
    ``kind``, ``size``, ``sha256``, ``mime``, ``caption``, ``strip``, ``client``, ``quota``,
    ``now``."""
    try:
        return _start(engine, blobs, secrets_dir, base_url, activity_id, **declared)
    except _TooManyOpen as exc:
        client = str(declared["client"])[:CLIENT_MAX]
        _audit(
            engine, _REFUSED, target="open-limit", outcome="too many open uploads",
            client=client, open_limit=MAX_OPEN,
        )  # fmt: skip
        raise ValueError(str(exc)) from None


def _start(
    engine: Engine,
    blobs: BlobStore,
    secrets_dir: Path,
    base_url: str,
    activity_id: str,
    *,
    kind: str,
    size: int,
    sha256: str,
    mime: str,
    caption: str | None,
    strip: bool,
    client: str,
    quota: int = DEFAULT_QUOTA_MB * 1024 * 1024,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or utc_now()
    client = client[:CLIENT_MAX]
    visibility = "private"
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    mime = (mime or "").strip().lower()
    if mime not in ALLOWED:
        raise ValueError(f"mime must be one of {', '.join(ALLOWED)}")
    if ALLOWED[mime] != kind:
        raise ValueError(f"{mime} is a {ALLOWED[mime]}, not a {kind}")
    sha256 = (sha256 or "").strip().lower()
    if not _SHA.fullmatch(sha256):
        raise ValueError("sha256 must be the 64 hex characters of the file's SHA-256")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValueError("size must be the file's size in bytes")
    limit = workout_media.MAX_VIDEO_BYTES if kind == "video" else workout_media.MAX_BYTES
    if size > limit:
        raise ValueError(
            f"a {kind} can be at most {limit // (1024 * 1024)} MB; this one is {_mb(size)}"
        )
    caption = (caption or "").strip() or None
    if caption and len(caption) > workout_media.MAX_CAPTION:
        raise ValueError(f"a caption can have at most {workout_media.MAX_CAPTION} characters")
    if kind == "video" and not video.available():
        raise ValueError("this install cannot take in videos yet (ffmpeg is not installed)")
    group, keys = workout_media._group(engine, activity_id)
    cleanup(engine, blobs, now=now)

    with engine.connect() as conn:
        live = [r for r in workout_media._rows(conn, keys) if r["removed_at"] is None]
    same = next((r for r in live if r["sha256"] == sha256), None)
    if same is not None:
        _audit(
            engine,
            _ISSUED,
            target=same["public_id"] or same["id"],
            outcome="duplicate",
            client=client,
            kind=kind,
            size=size,
        )
        return {
            "state": "duplicate",
            "note": "This file is already on the activity; nothing to upload.",
            "media": media_access.show(engine, same["id"]),
        }
    if len(live) >= workout_media.MAX_PER_WORKOUT:
        raise ValueError(
            f"a workout can have at most {workout_media.MAX_PER_WORKOUT} photos and videos"
        )

    with engine.begin() as conn:
        open_row = (
            conn.execute(
                select(media_transfer)
                .where(
                    media_transfer.c.client == client,
                    media_transfer.c.group_id == group,
                    media_transfer.c.sha256 == sha256,
                    media_transfer.c.size == size,
                    media_transfer.c.state == "open",
                    media_transfer.c.expires_at > now,
                )
                .order_by(media_transfer.c.created_at.desc())
            )
            .mappings()
            .first()
        )
        if open_row is not None:
            row = dict(open_row)
            if (
                (row["caption"] or None) != caption
                or bool(row["strip_location"]) != strip
                or row["content_type"] != mime
            ):
                raise ValueError(
                    "this file already has an open upload with a different caption, mime or "
                    "strip_location. Repeat the original declaration to continue it, or "
                    "finish it, or wait for it to expire (15 minutes after its last chunk), "
                    "then start again."
                )
            expires = min(
                now + timedelta(seconds=TTL_S),
                _aware(row["created_at"]) + timedelta(seconds=HARD_TTL_S),
            )
            conn.execute(
                update(media_transfer)
                .where(media_transfer.c.id == row["id"])
                .values(updated_at=now, expires_at=expires)
            )
            row.update(expires_at=expires)
            token = _token(secrets_dir, row["id"])
            return _started(base_url, row, token, resumed=True)
        opened = len(
            conn.execute(
                select(media_transfer.c.id).where(
                    media_transfer.c.client == client,
                    media_transfer.c.state == "open",
                    media_transfer.c.expires_at > now,
                )
            ).all()
        )
        if opened >= MAX_OPEN:
            raise _TooManyOpen(
                f"this connection already has {MAX_OPEN} uploads open; finish them, or wait "
                f"for the ones that are not continued to expire ({TTL_S // 60} minutes after "
                "their last chunk), then start again"
            )
        used, oldest = _used(conn, client, now - QUOTA_WINDOW)
        if used + size > quota:
            back = (oldest + QUOTA_WINDOW) if oldest else now
            raise ValueError(
                f"upload limit reached: a connection may add {_mb(quota)} of photos and videos "
                f"in 24 hours; this one has used {_mb(used)} and this file is {_mb(size)}. "
                f"Room comes back after {back.isoformat()}. The athlete can raise the limit "
                f"([server] media_upload_quota_mb)."
            )
        transfer_id = new_id("ul")
        token = _token(secrets_dir, transfer_id)
        row = {
            "id": transfer_id,
            "token_hash": _hash(token),
            "group_id": group,
            "media_id": None,
            "extension": None,
            "content_type": mime,
            "size": size,
            "sha256": sha256,
            "offset": 0,
            "caption": caption,
            "visibility": visibility,
            "strip_location": strip,
            "client": client,
            "state": "open",
            "created_at": now,
            "updated_at": now,
            "expires_at": now + timedelta(seconds=TTL_S),
        }
        conn.execute(media_transfer.insert().values(**row))
    _audit(
        engine,
        _ISSUED,
        target=transfer_id,
        outcome="ok",
        client=client,
        kind=kind,
        mime=mime,
        size=size,
        visibility=visibility,
        strip_location=strip,
    )
    directory(blobs).mkdir(parents=True, exist_ok=True)
    return _started(base_url, row, token, resumed=False)


def _started(base_url: str, row: dict[str, Any], token: str, *, resumed: bool) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}{UPLOAD_PATH}{token}"
    return {
        **_view(row, url),
        "resumed": resumed,
        "visibility": row["visibility"],
        "strip_location": bool(row["strip_location"]),
        "chunk_bytes": CHUNK_HINT,
        "max_chunk_bytes": MAX_CHUNK,
        "how": (
            "Send the file with PUT to url, in chunks of chunk_bytes or less, each with the header "
            "'Content-Range: bytes <first>-<last>/<size>' (one PUT without the header sends the "
            "whole file). Start at 'offset'. HEAD or GET on url answers how far the server is "
            "(header Upload-Offset); after a break continue from there. A chunk at the wrong "
            "place gets 409 with the right offset. When offset equals size, call "
            "vibesynergy_media_upload_finish with the upload_id. The address works only for this "
            "upload and stops working when it is finished or at expires_at (each chunk extends it)."
        ),
    }


# --- receiving chunks ---------------------------------------------------------------------


@dataclass
class Chunk:
    """A chunk the address accepted to receive: where it goes and how much may come."""

    transfer_id: str
    client: str
    path: Path
    start: int
    max_bytes: int
    expect: int | None
    size: int
    deadline: datetime  # the transfer's hard cap: a chunk still streaming past it is cut off
    touched: datetime


def _genuine(secrets_dir: Path, token: str) -> str:
    """The transfer id of an address whose signature holds; ``UploadRefused`` otherwise
    (logged only: anyone can send guesses)."""
    payload, dot, mac = token.partition(".")
    if not dot or len(token) > 512:
        raise UploadRefused("malformed")
    try:
        mac_bytes = mac.encode("ascii")
    except UnicodeEncodeError:
        raise UploadRefused("malformed") from None
    if not hmac.compare_digest(_mac(secrets_dir, payload).encode("ascii"), mac_bytes):
        raise UploadRefused("bad signature")
    try:
        found = json.loads(media_access._unb64(payload))["t"]
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise UploadRefused("malformed") from None
    if not isinstance(found, str):
        raise UploadRefused("malformed")
    return found


def _open_transfer(
    engine: Engine, blobs: BlobStore, secrets_dir: Path, token: str, now: datetime
) -> dict[str, Any]:
    """The row of a valid, open, unexpired address. Every refusal of a genuine address is
    audited once (``_refuse``); a wrong signature is only logged."""
    try:
        transfer_id = _genuine(secrets_dir, token)
    except UploadRefused as exc:
        log.info("media upload address refused: %s", exc.reason)
        raise
    with engine.connect() as conn:
        row = _row(conn, transfer_id)
    if row is None or row["token_hash"] != _hash(token):
        raise UploadRefused("unknown upload")
    client = row["client"] or ""
    if row["state"] != "open":
        _refuse(engine, transfer_id, row["state"] if row["state"] != "complete" else "used", client)
        raise UploadRefused("used" if row["state"] == "complete" else row["state"], 410)
    if _aware(row["expires_at"]) <= now:
        _expire(engine, blobs, transfer_id)
        _refuse(engine, transfer_id, "expired", client)
        raise UploadRefused("expired", 410)
    return row


def _expire(engine: Engine, blobs: BlobStore, transfer_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            update(media_transfer)
            .where(media_transfer.c.id == transfer_id, media_transfer.c.state == "open")
            .values(state="expired")
        )
    # the part file goes only when no chunk is writing to it; else the daily cleanup does it
    if _claim(transfer_id):
        try:
            _unpart(blobs, transfer_id)
        finally:
            _release(transfer_id)


def progress(
    engine: Engine, blobs: BlobStore, secrets_dir: Path, token: str, *, now: datetime | None = None
) -> dict[str, Any]:
    """How far an open upload is (``HEAD`` and ``GET``); nothing is changed."""
    row = _open_transfer(engine, blobs, secrets_dir, token, now or utc_now())
    return {"offset": row["offset"], "size": row["size"], "complete": row["offset"] >= row["size"]}


_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+|\*)")


def begin_chunk(
    engine: Engine,
    blobs: BlobStore,
    secrets_dir: Path,
    token: str,
    content_range: str | None,
    content_length: str | None,
    *,
    now: datetime | None = None,
) -> Chunk:
    """Check an address and a chunk's place before any byte is read. The caller must call
    ``end_chunk`` or ``abort_chunk``. ``UploadRefused`` carries the status to answer."""
    now = now or utc_now()
    row = _open_transfer(engine, blobs, secrets_dir, token, now)
    transfer_id, size, offset = row["id"], row["size"], row["offset"]
    if content_range:
        match = _RANGE.fullmatch(content_range.strip())
        if match is None:
            raise UploadRefused("bad range", 400, offset)
        low, high, total = match.groups()
        first, last = int(low), int(high)
        if total != "*" and int(total) != size:
            raise UploadRefused("wrong total", 400, offset)
        if last < first or last >= size:
            raise UploadRefused("range outside the file", 413 if last >= size else 400, offset)
        expect: int | None = last - first + 1
    else:
        first = 0
        expect = int(content_length) if content_length and content_length.isdigit() else None
    if first != offset:
        raise UploadRefused("wrong offset", 409, offset)
    room = size - first
    if expect is not None and expect > min(room, MAX_CHUNK):
        raise UploadRefused("chunk too large", 413, offset)
    if not _claim(transfer_id):
        raise UploadRefused("busy", 409, offset)
    path = _part(blobs, transfer_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch()
    deadline = _aware(row["created_at"]) + timedelta(seconds=HARD_TTL_S)
    return Chunk(
        transfer_id, row["client"] or "", path, first, min(room, MAX_CHUNK), expect, size,
        deadline, now,
    )  # fmt: skip


def abort_chunk(chunk: Chunk) -> None:
    _release(chunk.transfer_id)


def check_chunk(engine: Engine, chunk: Chunk, *, now: datetime | None = None) -> None:
    """Called while a chunk's bytes arrive: refuses (410) once the transfer's hard cap has
    passed, and every ``TOUCH_S`` seconds counts the arriving bytes as activity, so a slow but
    honest chunk is not expired by the idle window mid-stream (bounded by the hard cap)."""
    now = now or utc_now()
    if now >= chunk.deadline:
        raise UploadRefused("expired", 410, chunk.start)
    if (now - chunk.touched).total_seconds() < TOUCH_S:
        return
    expires = min(now + timedelta(seconds=TTL_S), chunk.deadline)
    with engine.begin() as conn:
        found = conn.execute(
            update(media_transfer)
            .where(
                media_transfer.c.id == chunk.transfer_id,
                media_transfer.c.state == "open",
                media_transfer.c.offset == chunk.start,
            )
            .values(updated_at=now, expires_at=expires)
        )
    if not found.rowcount:
        raise UploadRefused("expired", 410, chunk.start)
    chunk.touched = now


def end_chunk(
    engine: Engine, chunk: Chunk, received: int, *, now: datetime | None = None
) -> dict[str, Any]:
    """Record a chunk that arrived whole; answer where the upload is now. ``UploadRefused``
    when the transfer is no longer open (410) or no longer at this offset (409)."""
    now = now or utc_now()
    try:
        if received <= 0 or (chunk.expect is not None and received != chunk.expect):
            raise UploadRefused("chunk incomplete", 400, chunk.start)
        if now >= chunk.deadline:
            raise UploadRefused("expired", 410, chunk.start)
        new = chunk.start + received
        expires = min(now + timedelta(seconds=TTL_S), chunk.deadline)
        with engine.begin() as conn:
            found = conn.execute(
                update(media_transfer)
                .where(
                    media_transfer.c.id == chunk.transfer_id,
                    media_transfer.c.state == "open",
                    media_transfer.c.offset == chunk.start,
                )
                .values(offset=new, updated_at=now, expires_at=expires)
            )
            row = None if found.rowcount else _row(conn, chunk.transfer_id)
        if not found.rowcount:
            if row is None or row["state"] != "open":
                raise UploadRefused("expired", 410, chunk.start)
            raise UploadRefused("wrong offset", 409, row["offset"])
        if chunk.start == 0 and not _once(engine, _USED, chunk.transfer_id):
            _audit(
                engine,
                _USED,
                target=chunk.transfer_id,
                outcome="ok",
                client=chunk.client,
                bytes=received,
            )
        return {"offset": new, "size": chunk.size, "complete": new >= chunk.size}
    finally:
        _release(chunk.transfer_id)


def refuse_chunk(engine: Engine, chunk: Chunk, reason: str) -> None:
    """Audit a refused chunk (once per upload) and let the next one in."""
    try:
        _refuse(engine, chunk.transfer_id, reason, chunk.client)
    finally:
        _release(chunk.transfer_id)


# --- finishing ----------------------------------------------------------------------------


def _fail(engine: Engine, blobs: BlobStore, row: dict[str, Any], reason: str) -> Refused:
    """Close a transfer whose file cannot be taken in; the quota is given back."""
    with engine.begin() as conn:
        conn.execute(
            update(media_transfer)
            .where(media_transfer.c.id == row["id"])
            .values(state="rejected", updated_at=utc_now())
        )
    _unpart(blobs, row["id"])
    _refuse(engine, row["id"], reason, row["client"] or "")
    return Refused(reason)


def finish(
    engine: Engine,
    blobs: BlobStore,
    upload_id: str,
    *,
    client: str,
    author: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Verify the file, store it through the workout-media pipeline and read it back.

    ``ValueError`` (``Refused``) with a message for the agent when it cannot be taken in:
    not all bytes there yet (the message says where to continue), wrong size or checksum, a
    type that does not match what was declared or is not allowed, a photo that cannot be read,
    a full workout. The upload is then closed; start a new one."""
    now = now or utc_now()
    client = client[:CLIENT_MAX]
    with engine.connect() as conn:
        row = _row(conn, upload_id)
    if row is None or row["client"] != client:
        raise ValueError(
            f"no upload {upload_id!r} for this connection (see vibesynergy_media_upload_start)"
        )
    if row["state"] == "complete":  # asked twice: say the same again
        return _done(engine, row, state="added", duplicate=False, repeated=True)
    if row["state"] != "open":
        raise Refused(
            f"this upload is {row['state']}; start a new one with vibesynergy_media_upload_start"
        )
    if _aware(row["expires_at"]) <= now:
        _expire(engine, blobs, upload_id)
        _refuse(engine, upload_id, "expired", client)
        raise Refused("this upload expired; start a new one with vibesynergy_media_upload_start")
    if row["offset"] < row["size"]:
        raise Refused(
            f"the file is not all there: {row['offset']} of {row['size']} bytes arrived. "
            "Continue with PUT from that offset (HEAD on the upload address says where the "
            "server is), then finish again."
        )
    if not _claim(upload_id):
        raise Refused("a chunk of this upload is still arriving; try again in a moment")
    try:
        return _finish(engine, blobs, row, author or client, now)
    finally:
        _release(upload_id)


def _finish(
    engine: Engine, blobs: BlobStore, row: dict[str, Any], author: str, now: datetime
) -> dict[str, Any]:
    path = _part(blobs, row["id"])
    if not path.exists() or path.stat().st_size < row["size"]:
        raise _fail(engine, blobs, row, "the received file is missing; start again")
    with path.open("r+b") as fh:
        fh.truncate(row["size"])  # a chunk that failed half way may have left bytes after it
    if file_sha256(path) != row["sha256"]:
        raise _fail(
            engine, blobs, row,
            "the SHA-256 of the received file does not match the one declared; "
            "check the file and start a new upload",
        )  # fmt: skip
    with path.open("rb") as fh:
        head = fh.read(16)
    found = sniff(head)
    if found is None:
        raise _fail(
            engine, blobs, row,
            "the file is not a JPEG, PNG, GIF, WebP, MP4 or MOV file (judged by its content)",
        )  # fmt: skip
    kind, mime = found
    if mime != row["content_type"] and not (
        kind == "video" and row["content_type"] in ("video/mp4", "video/quicktime")
    ):
        raise _fail(
            engine, blobs, row,
            f"the file is {mime}, not the {row['content_type']} that was declared",
        )  # fmt: skip
    strip = bool(row["strip_location"])
    result: dict[str, Any]
    try:
        if kind == "photo":
            data = path.read_bytes()
            if strip:
                data = strip_location(data, mime)
            result = workout_media.add(
                engine, blobs, row["group_id"], data, caption=row["caption"],
                visibility=row["visibility"], author=author, now=now,
            )  # fmt: skip
        else:
            result = _add_video(engine, blobs, row, path, strip, author, now)
    except (workout_media.NotAPhoto, workout_media.TooLarge, workout_media.TooMany) as exc:
        raise _fail(engine, blobs, row, str(exc)) from exc
    except (workout_media.NoVideoTool, Refused) as exc:
        raise _fail(engine, blobs, row, str(exc)) from exc
    media_id = result.get("media")
    if not media_id:
        raise _fail(engine, blobs, row, "the file could not be taken in")
    with engine.begin() as conn:
        conn.execute(
            update(media_transfer)
            .where(media_transfer.c.id == row["id"])
            .values(state="complete", media_id=media_id, updated_at=now)
        )
    _unpart(blobs, row["id"])
    done = {**row, "media_id": media_id, "state": "complete"}
    duplicate = result["state"] == "same"
    _audit(
        engine,
        _FINISHED,
        target=row["id"],
        outcome="duplicate" if duplicate else "ok",
        client=row["client"] or "",
        kind=kind,
        size=row["size"],
        strip_location=strip,
    )
    return _done(
        engine, done, state=result["state"], duplicate=duplicate,
        restored=bool(result.get("restored")), repeated=False,
    )  # fmt: skip


def _add_video(engine, blobs, row, path: Path, strip: bool, author: str, now: datetime):
    if not video.available():
        raise workout_media.NoVideoTool("ffmpeg is not installed")
    kwargs: dict[str, Any] = {
        "caption": row["caption"],
        "visibility": row["visibility"],
        "author": author,
        "now": now,
    }
    if not strip:
        return workout_media.add_video(engine, blobs, row["group_id"], path, **kwargs)
    with tempfile.TemporaryDirectory(prefix="vs-upload-") as tmp:
        clean = Path(tmp) / "original"
        try:
            video.strip(path, clean)  # remuxed without metadata: no place, no encoder tag
        except video.NotAVideo as exc:
            raise workout_media.NotAPhoto(str(exc)) from exc
        return workout_media.add_video(engine, blobs, row["group_id"], clean, **kwargs)


def _done(
    engine: Engine,
    row: dict[str, Any],
    *,
    state: str,
    duplicate: bool,
    repeated: bool,
    restored: bool = False,
) -> dict[str, Any]:
    """What was stored, read back from the store (not echoed from the declaration)."""
    try:
        stored = media_access.show(engine, row["media_id"])
    except ValueError:
        if not duplicate and not repeated:
            raise
        stored = None  # the item it is the same as is not for this reader
    note = "Stored."
    if duplicate:
        note = "This file was already on the activity; nothing new was stored."
    if stored is None:
        note = "This file is on the activity already; its item cannot be shown here."
    return {
        "upload_id": row["id"],
        "state": "duplicate" if duplicate else "stored",
        "restored": restored,
        "repeated": repeated,
        "location_stripped_from_original": bool(row["strip_location"]),
        "note": note,
        "media": stored,
    }


# --- housekeeping -------------------------------------------------------------------------


def cleanup(engine: Engine, blobs: BlobStore, *, now: datetime | None = None) -> dict[str, int]:
    """Expire open transfers that were not continued and remove their part files, remove part
    files nobody owns, and drop finished rows older than ``KEEP_DAYS``. Never raises."""
    now = now or utc_now()
    out = {"expired": 0, "files": 0, "rows": 0}
    try:
        with engine.begin() as conn:
            due = [
                r.id
                for r in conn.execute(
                    select(media_transfer.c.id).where(
                        media_transfer.c.state == "open", media_transfer.c.expires_at <= now
                    )
                )
            ]
            if due:
                conn.execute(
                    update(media_transfer)
                    .where(media_transfer.c.id.in_(due))
                    .values(state="expired")
                )
            out["expired"] = len(due)
            gone = conn.execute(
                media_transfer.delete().where(
                    media_transfer.c.state != "open",
                    media_transfer.c.updated_at < now - timedelta(days=KEEP_DAYS),
                )
            )
            out["rows"] = gone.rowcount or 0
            live = {
                r.id
                for r in conn.execute(
                    select(media_transfer.c.id).where(media_transfer.c.state == "open")
                )
            }
        folder = directory(blobs)
        if folder.is_dir():
            for part in folder.glob("*.part"):
                if part.stem not in live and _claim(part.stem):
                    try:
                        with engine.connect() as conn:  # re-check under the claim
                            row = _row(conn, part.stem)
                        if row is None or row["state"] != "open":
                            part.unlink(missing_ok=True)
                            out["files"] += 1
                    finally:
                        _release(part.stem)
    except Exception:
        log.exception("cleaning up media uploads failed")
    return out
