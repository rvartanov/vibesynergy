"""Photos and files in the chat with the AI coach (#1014, docs/design/chat-files.md).

The athlete adds a photo or a file in the message field. It is stored at once, so leaving the
app loses nothing, and waits there (a use without ``message_id``) until the message is sent or
the athlete takes it out. After that it stays until the athlete removes it, or deletes the last
conversation it stands in. A file can be put in a message again; it is stored once.

**What is kept.** A photo: two JPEG sizes without the camera's metadata, so neither the place
nor the time it was taken; the original file is not stored. A file (PDF, CSV or text): the file
itself, for the athlete to open again, and what the AI coach can read of it: its words, or for a
scan its pages as pictures. The browser reads a PDF, as for lab results (#219).

**Where.** In a folder of its own in the data folder, readable by the service only, each file
under the file's random id. Not in the blob store: that keeps one copy of equal files for
the whole archive and never deletes, and here removing means gone. Nothing of it is part of a
share link or a publication, and names and contents never reach a log.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import secrets
import threading
import time
import warnings
from collections.abc import Iterable
from datetime import timedelta
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy import Engine, String, cast, delete, func, literal, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import workout_media
from vibesynergy.store.schema import audit_log, chat_file, chat_file_use, chat_message

log = logging.getLogger(__name__)

PHOTO, FILE = "photo", "file"
ATHLETE, COACH = "athlete", "coach"
PDF = "application/pdf"
CSV = "text/csv"
PLAIN = "text/plain"
MAX_WAITING = 10  # in one message field
MAX_FILE_BYTES = 20 * 1024 * 1024  # as for a lab report; a wrong file must not hang the page
MAX_PAGES = 20  # of a scan, as pictures
MAX_PAGE_PIXELS = 25_000_000  # the browser makes them far smaller
# Far more than a schedule or an export of a season; a longer text would push the conversation
# out of what a model can keep in mind. It is refused whole, never cut.
MAX_TEXT = 200_000
NAME_CHARS = 120
# Reading pictures takes memory: one upload at a time.
_READING = threading.Lock()
LEFT_AFTER_S = 3600  # an upload that writes now has no row yet
LISTED = 50  # files in one answer of the lookup tool
PIECE = 15_000  # characters of a file's text in one answer of the lookup tool
_ID = re.compile(r"cfl_[0-9a-f]{32}")
VIEW, THUMB, ORIGINAL = "view.jpg", "thumb.jpg", "file"


class Refused(ValueError):
    """The photo or file cannot be added; ``code`` picks the page's own text."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def folder(data_dir: Path) -> Path:
    return Path(data_dir) / "chat-files"


def _page(number: int) -> str:
    return f"page-{number:02d}.jpg"


def _path(root: Path, file_id: str, part: str) -> Path:
    return root / f"{file_id}.{part}"


def _write(root: Path, file_id: str, parts: dict[str, bytes]) -> None:
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    for part, data in parts.items():
        fd = os.open(_path(root, file_id, part), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(data)


def drop(root: Path, file_ids: Iterable[str]) -> None:
    """Delete the bytes of these files. Their rows are gone already, so one that cannot be
    deleted now is left to ``tidy``."""
    for file_id in file_ids:
        for path in root.glob(f"{file_id}.*"):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.warning("chat: a removed file could not be deleted yet")


def clean_name(name: Any) -> str | None:
    """The file's own name, without a folder and on one line."""
    value = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(name or "")).split())
    value = re.split(r"[/\\]", value)[-1].strip()
    if len(value) > NAME_CHARS:
        stem, dot, end = value.rpartition(".")
        end = f"{dot}{end}" if stem and len(end) <= 8 else ""
        value = (stem if end else value)[: NAME_CHARS - len(end) - 1] + "…" + end
    return value or None


def _photo(data: bytes) -> workout_media.Processed:
    try:
        return workout_media.process(data)
    except workout_media.TooLarge as exc:
        raise Refused("This photo is too large.", "too_large") from exc
    except workout_media.NotAPhoto as exc:
        raise Refused("This photo cannot be read.", "unreadable") from exc


def _scan_page(data: bytes) -> bytes:
    """A page of a scan as a new JPEG; its size is checked before it is unpacked."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as img:
                too_large = img.width * img.height > MAX_PAGE_PIXELS
    except Image.DecompressionBombError:  # so large that Pillow does not open it
        too_large = True
    except (OSError, ValueError, SyntaxError) as exc:
        raise Refused("This scan cannot be read.", "unreadable") from exc
    if too_large:
        raise Refused("A page of this scan is too large.", "too_large")
    return _photo(data).display


def _words(data: bytes) -> str:
    """The text of a CSV or text file; refused when it is something else."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp1252")
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise Refused("Choose a photo, a PDF, a CSV or a text file.", "kind")


def _read(
    data: bytes, name: str | None, text: str | None, pages: list[bytes]
) -> tuple[dict[str, Any], dict[str, bytes]]:
    """The row's values and the files to keep."""
    if not data:
        raise Refused("This file is empty.", "empty")
    if data.lstrip()[:5] == b"%PDF-":
        if len(data) > MAX_FILE_BYTES:
            raise Refused("This file is too large.", "too_large")
        if len(pages) > MAX_PAGES:
            raise Refused(f"A scan can have at most {MAX_PAGES} pages.", "too_long")
        words = (text or "").strip()
        if not words and not pages:
            raise Refused("Nothing in this PDF can be read.", "unreadable")
        kind, content_type = FILE, PDF
        parts = {ORIGINAL: data}
        for number, page in enumerate(pages, 1):
            parts[_page(number)] = _scan_page(page)
    elif _looks_like_picture(data):
        photo = _photo(data)
        return (
            {
                "kind": PHOTO,
                "content_type": "image/jpeg",
                "size": len(photo.display),
                "width": photo.width,
                "height": photo.height,
            },
            {VIEW: photo.display, THUMB: photo.thumb},
        )
    else:
        if len(data) > MAX_FILE_BYTES:
            raise Refused("This file is too large.", "too_large")
        words, pages = _words(data).strip(), []
        if not words:
            raise Refused("This file is empty.", "empty")
        kind = FILE
        content_type = CSV if str(name or "").lower().endswith(".csv") else PLAIN
        parts = {ORIGINAL: data}
    if len(words) > MAX_TEXT:
        raise Refused("There is too much text in this file for the chat.", "too_long")
    return (
        {
            "kind": kind,
            "content_type": content_type,
            "size": len(data),
            "pages": len(pages) or None,
            "text": words or None,
        },
        parts,
    )


def _looks_like_picture(data: bytes) -> bool:
    return (
        data.startswith((b"\xff\xd8\xff", b"\x89PNG", b"GIF8"))
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        or data[4:8] == b"ftyp"  # HEIC and AVIF: refused as a photo, not as a text
    )


def view(row: Any) -> dict[str, Any]:
    """What the page shows of a file; its text stays out."""
    return {
        "id": row["id"],
        "origin": row["origin"],
        "kind": row["kind"],
        "name": row["name"],
        "content_type": row["content_type"],
        "size": row["size"],
        "width": row["width"],
        "height": row["height"],
        "pages": row["pages"],
        "at": row["created_at"].isoformat(),
        "removed": row["removed_at"] is not None,
    }


def _audit(
    conn: Any, action: str, file: Any, now: Any, *, actor="portal", author: str | None = "user"
) -> None:
    conn.execute(
        audit_log.insert().values(
            at=now,
            actor=actor,
            action=action,
            author=author,
            target=f"chat_file:{file['id']}",
            detail={"kind": file["kind"]},
        )
    )


def _waits(session_id: int) -> Any:
    return (chat_file_use.c.session_id == session_id) & chat_file_use.c.message_id.is_(None)


def _wait(conn: Any, session_id: int, file_id: str) -> None:
    """Put a file in the message field of a session; there already is fine. One statement, so
    a file that is removed at this moment does not come back. LookupError when it is gone."""
    conn.execute(
        insert(chat_file_use)
        .from_select(
            ["file_id", "session_id"],
            select(chat_file.c.id, literal(session_id)).where(
                chat_file.c.id == file_id, chat_file.c.removed_at.is_(None)
            ),
        )
        .on_conflict_do_nothing()
    )
    there = select(chat_file_use.c.id).where(_waits(session_id), chat_file_use.c.file_id == file_id)
    if conn.scalar(there) is None:
        raise LookupError(file_id)
    # Counted after the write, so two at once cannot both pass.
    count = conn.scalar(select(func.count()).where(_waits(session_id)))
    if int(count or 0) > MAX_WAITING:
        raise Refused(f"At most {MAX_WAITING} in one message.", "too_many")


def send(conn: Any, session_id: int, message_id: int, file_ids: Iterable[str]) -> None:
    """Inside the transaction that stores a message: these files go from the message field
    to the message; others stay waiting. LookupError when one is no longer there, so that
    what the athlete saw is what is sent."""
    wanted = set(file_ids)
    sent = conn.execute(
        update(chat_file_use)
        .where(_waits(session_id), chat_file_use.c.file_id.in_(wanted))
        .values(message_id=message_id)
    )
    if sent.rowcount != len(wanted):
        raise LookupError("a file is no longer there")


def _drop_unused(conn: Any, file_ids: list[str]) -> set[str]:
    """Delete the rows of these files that stand nowhere any more; which ones."""
    used = select(chat_file_use.c.file_id)
    return set(
        conn.scalars(
            delete(chat_file)
            .where(chat_file.c.id.in_(file_ids), chat_file.c.id.not_in(used))
            .returning(chat_file.c.id)
        )
    )


def add(
    engine: Engine,
    root: Path,
    session_id: int,
    data: bytes,
    *,
    name: Any = None,
    text: str | None = None,
    pages: list[bytes] | None = None,
) -> dict[str, Any]:
    """Keep a photo or file of the athlete, in the message field of this session. ``text`` and
    ``pages``: what the browser read of a PDF. Raises ``Refused``, or LookupError when the
    conversation is gone."""
    shown = clean_name(name)
    with _READING:
        values, parts = _read(data, shown, text, pages or [])
    file_id = f"cfl_{secrets.token_hex(16)}"
    now = utc_now()
    row = {
        **dict.fromkeys(c.name for c in chat_file.columns),
        **values,
        "id": file_id,
        "origin": ATHLETE,
        "name": shown,
        "created_at": now,
    }
    try:
        _write(root, file_id, parts)
        with engine.begin() as conn:
            conn.execute(chat_file.insert().values(row))
            _wait(conn, session_id, file_id)
            _audit(conn, "chat.file.add", row, now)
    except IntegrityError as exc:  # the conversation was deleted meanwhile
        drop(root, [file_id])
        raise LookupError(session_id) from exc
    except BaseException:
        drop(root, [file_id])
        raise
    return view(row)


# A cell a spreadsheet would run instead of show. After + - or @ only what calls a function, a
# program or another sheet: "-5", "- warm-up (10 min)" and "@home" stay as they are.
# A sum of numbers or cells after + or - ("+1+1", "-A1*2") is worked out too.
_TERM = r"\(*\s*(?:\$?[a-z]{1,3}\$?\d+|\d+(?:[.,]\d+)?%?)\s*\)*"
_SUM = re.compile(
    rf"\s*[+-]\s*(?:{_TERM}(?:\s*[-+*/^&<>=]+\s*{_TERM})+|\(*\$?[a-z]{{1,3}}\$?\d+\)*)\s*",
    re.IGNORECASE,
)
_FORMULA = re.compile(
    r"\s*(?:=|[+@-].*(?:[\w.]\(|\(\s*[\"']|\||!\s*\$?[a-z]+\$?\d))|[\t\r]",
    re.DOTALL | re.IGNORECASE,
)


def _cell(value: Any, decimal: str) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value).replace(".", decimal)
    if not isinstance(value, str | int):
        raise Refused("A cell is text or a number.", "unreadable")
    text = str(value)
    runs = isinstance(value, str) and (_FORMULA.match(text) or _SUM.fullmatch(text))
    return f"'{text}" if runs else text


def compose(name: Any, *, text: Any = None, rows: Any = None, comma: bool = True) -> dict[str, Any]:
    """A file the AI coach makes, not stored yet: ``rows`` become a CSV, ``text`` a text file.
    ``comma``: the athlete writes 1,5; his spreadsheet then expects ";" between the cells.
    Raises ``Refused`` with a line for the AI coach."""
    if (text is None) == (rows is None):
        raise Refused("Give either text or rows.", "unreadable")
    shown = re.sub(r"\.(csv|txt|md)$", "", clean_name(name) or "", flags=re.IGNORECASE).strip()
    if not shown:
        raise Refused("Give the file a name.", "unreadable")
    if rows is not None:
        if not isinstance(rows, list) or not all(isinstance(r, list) for r in rows):
            raise Refused("rows is a list of rows, each a list of cells.", "unreadable")
        out = io.StringIO()
        write = csv.writer(out, delimiter=";" if comma else ",", lineterminator="\r\n")
        write.writerows([[_cell(c, "," if comma else ".") for c in r] for r in rows])
        words = out.getvalue()
        # With the mark a spreadsheet needs to read the accents.
        kind, end, data = CSV, ".csv", words.encode("utf-8-sig")
    else:
        if not isinstance(text, str):
            raise Refused("text is plain text.", "unreadable")
        words = text
        kind, end, data = PLAIN, ".txt", words.encode()
    if not words.strip():
        raise Refused("This file is empty.", "empty")
    if len(words) > MAX_TEXT:
        raise Refused(f"A file has at most {MAX_TEXT} characters.", "too_long")
    return {
        "id": f"cfl_{secrets.token_hex(16)}",
        "name": clean_name(shown + end),
        "content_type": kind,
        "text": words.strip(),
        "data": data,
    }


def keep_made(
    conn: Any,
    root: Path,
    session_id: int,
    message_id: int,
    made: dict[str, Any],
    *,
    actor: str,
    labs: bool = False,
) -> None:
    """Inside a transaction: put a file of ``compose`` under the AI coach's message. The caller
    drops its bytes (``drop``) when the transaction fails. ``labs``: made with lab results in
    view. That is written here too, so a turn that is cut off leaves no file without it."""
    now = utc_now()
    count = select(func.count()).where(chat_file_use.c.message_id == message_id)
    if int(conn.scalar(count) or 0) >= MAX_WAITING:
        raise Refused(f"At most {MAX_WAITING} files under one answer.", "too_many")
    _write(root, made["id"], {ORIGINAL: made["data"]})
    row = {
        **dict.fromkeys(c.name for c in chat_file.columns),
        **{k: made[k] for k in ("id", "name", "content_type", "text")},
        "kind": FILE,
        "size": len(made["data"]),
        "origin": COACH,
        "created_at": now,
    }
    conn.execute(chat_file.insert().values(row))
    conn.execute(
        chat_file_use.insert().values(
            file_id=made["id"], session_id=session_id, message_id=message_id
        )
    )
    if labs:
        of = chat_message.c.id == message_id
        tools = conn.scalar(select(chat_message.c.tools).where(of)) or []
        mark = {"tool": "vibesynergy_chat_file", "ok": True, "labs": [made["id"]]}
        conn.execute(update(chat_message).where(of).values(tools=[*tools, mark]))
    _audit(conn, "chat.file.make", row, now, actor=actor, author=None)


def make(
    engine: Engine, root: Path, session_id: int, message_id: int, made: dict, *, labs: bool
) -> None:
    """Keep a file of ``compose`` under an answer of the built-in AI coach."""
    try:
        with engine.begin() as conn:
            keep_made(conn, root, session_id, message_id, made, actor="coach_runner", labs=labs)
    except BaseException:
        drop(root, [made["id"]])
        raise


def put_in(engine: Engine, session_id: int, file_id: str) -> None:
    """Put a kept file in the message field of a session again. LookupError when it is gone."""
    try:
        with engine.begin() as conn:
            _wait(conn, session_id, file_id)
    except IntegrityError as exc:  # the conversation was deleted meanwhile
        raise LookupError(session_id) from exc


def take_out(engine: Engine, root: Path, session_id: int, file_id: str) -> None:
    """Take a file out of the message field. One that stands nowhere else is gone."""
    with engine.begin() as conn:
        conn.execute(
            delete(chat_file_use).where(_waits(session_id), chat_file_use.c.file_id == file_id)
        )
        gone = _drop_unused(conn, [file_id])
    if gone:
        drop(root, [file_id])


def get(engine: Engine, file_id: str) -> dict[str, Any]:
    """One file; LookupError when there is none."""
    with engine.connect() as conn:
        row = conn.execute(select(chat_file).where(chat_file.c.id == file_id)).mappings().first()
    if row is None:
        raise LookupError(file_id)
    return dict(row)


def waiting(engine: Engine, session_id: int) -> list[dict[str, Any]]:
    """What stands in the message field of this session, in the order it was put there."""
    query = (
        select(chat_file)
        .join(chat_file_use, chat_file_use.c.file_id == chat_file.c.id)
        .where(_waits(session_id))
        .order_by(chat_file_use.c.id)
    )
    with engine.connect() as conn:
        return [view(row) for row in conn.execute(query).mappings()]


def kept(engine: Engine) -> list[dict[str, Any]]:
    """The files of every conversation, newest first: those that stand in a message."""
    return [view(row) for row in sent_rows(engine)]


def of_messages(engine: Engine, message_ids: Iterable[int]) -> dict[int, list[dict[str, Any]]]:
    """The files of each of these messages, whole rows, in the order they were added; also
    those removed since."""
    found: dict[int, list[dict[str, Any]]] = {}
    query = (
        select(chat_file_use.c.message_id, chat_file)
        .join(chat_file, chat_file_use.c.file_id == chat_file.c.id)
        .where(chat_file_use.c.message_id.in_(list(message_ids)))
        .order_by(chat_file_use.c.id)
    )
    with engine.connect() as conn:
        for row in conn.execute(query).mappings():
            found.setdefault(row["message_id"], []).append(dict(row))
    return found


def about_labs(engine: Engine, row: Any) -> bool:
    """Whether a file is about lab results: its name or words say so, the athlete's words in a
    message it stands in, or an answer that looked at it (``chat.labs_item``). A picture itself
    cannot be checked."""
    from vibesynergy.query import publication_insight

    name = re.sub(r"[_.\-]+", " ", row["name"] or "")
    if publication_insight.about_labs(f"{name}\n{row['text'] or ''}", engine):
        return True
    with engine.connect() as conn:
        said = conn.scalars(
            select(chat_message.c.text)
            .join(chat_file_use, chat_file_use.c.message_id == chat_message.c.id)
            .where(chat_file_use.c.file_id == row["id"])
        ).all()
        answers = conn.scalars(
            select(chat_message.c.tools).where(
                cast(chat_message.c.tools, String).contains(row["id"], autoescape=True)
            )
        ).all()
    if any(row["id"] in (t.get("labs") or []) for tools in answers for t in tools or []):
        return True
    return any(publication_insight.about_labs(text or "", engine) for text in said)


def marked_labs(tools: Any) -> set[str]:
    """The files an answer's marks (``chat.labs_item``) call lab results."""
    return {str(i) for t in tools or [] for i in t.get("labs") or []}


def lab_marks_of(engine: Engine, session_id: int) -> set[str]:
    """The files that this conversation makes known as lab results, or holds as such."""
    with engine.connect() as conn:
        of = chat_message.c.session_id == session_id
        marked = {
            i
            for tools in conn.scalars(select(chat_message.c.tools).where(of))
            for i in marked_labs(tools)
        }
        query = (
            select(chat_file)
            .join(chat_file_use, chat_file_use.c.file_id == chat_file.c.id)
            .where(chat_file_use.c.session_id == session_id)
        )
        rows = {r["id"]: dict(r) for r in conn.execute(query).mappings()}
    return marked | {i for i, row in rows.items() if about_labs(engine, row)}


def carry_labs(conn: Any, file_ids: Iterable[str]) -> None:
    """Inside the transaction that deletes a conversation: the files of it that are still
    somewhere stay lab results. The mark goes on the newest message that is left, as one that
    says nothing about that message itself (``ok`` false)."""
    known = set(file_ids)
    left = sorted(i for i in conn.scalars(select(chat_file.c.id)) if i in known)
    if not left:
        return
    newest = select(chat_message.c.id, chat_message.c.tools).order_by(chat_message.c.id.desc())
    row = conn.execute(newest.limit(1)).first()
    if row is None:
        return
    mark = {"tool": "vibesynergy_chat_file", "ok": False, "labs": left}
    conn.execute(
        update(chat_message)
        .where(chat_message.c.id == row.id)
        .values(tools=[*(row.tools or []), mark])
    )


def pictures_of(engine: Engine, file_ids: Iterable[str]) -> list[str]:
    """Which of these files are photos or scans: the ones without words of their own to say
    what they are about."""
    query = select(chat_file.c.id).where(chat_file.c.id.in_(file_ids), chat_file.c.text.is_(None))
    with engine.connect() as conn:
        return list(conn.scalars(query))


def brief(engine: Engine, row: Any) -> dict[str, Any]:
    """A file in a list an AI reads: which one, not what is in it. The name of a lab report can
    say what was tested, so it stays out (``labs``)."""
    labs = about_labs(engine, row)
    out = {
        "id": row["id"],
        "from": "athlete" if row["origin"] == ATHLETE else "AI coach",
        "kind": row["kind"],
        "name": None if labs or row["kind"] == PHOTO else row["name"],
        "pages": row["pages"],
        "added": row["created_at"].isoformat(),
    }
    if labs:
        out["labs"] = True
    if row["removed_at"] is not None:
        out["removed"] = True
    return out


def sent_rows(engine: Engine) -> list[dict[str, Any]]:
    """The files that stand in a message, newest first, whole rows."""
    sent = select(chat_file_use.c.file_id).where(chat_file_use.c.message_id.is_not(None))
    query = (
        select(chat_file)
        .where(chat_file.c.removed_at.is_(None), chat_file.c.id.in_(sent))
        .order_by(chat_file.c.created_at.desc(), chat_file.c.id)
    )
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(query).mappings()]


def sent_row(engine: Engine, file_id: str) -> dict[str, Any]:
    """One file an AI may read: sent, and not removed since. What still waits in the message
    field was not given to anyone. LookupError otherwise."""
    in_message = select(chat_file_use.c.id).where(
        chat_file_use.c.file_id == file_id, chat_file_use.c.message_id.is_not(None)
    )
    with engine.connect() as conn:
        sent = conn.scalar(in_message.limit(1)) is not None
    row = get(engine, file_id) if sent else None
    if row is None or row["removed_at"] is not None:
        raise LookupError(file_id)
    return row


def piece(text: str, start: int) -> tuple[str, int | None]:
    """The part of a text from ``start`` that fits in one answer, and where the next starts
    (None: this was the last)."""
    part = text[start : start + PIECE]
    while len(json.dumps(part, ensure_ascii=False)) > PIECE + 2:
        part = part[: len(part) * 4 // 5]
    after = start + len(part)
    return part, after if after < len(text) else None


def picture(root: Path, row: Any, page: int = 1) -> bytes | None:
    """The JPEG of a photo, or of one page of a scan; None when there is none."""
    if row["kind"] == PHOTO:
        part = VIEW if page == 1 else None
    else:
        part = _page(page) if 1 <= page <= (row["pages"] or 0) else None
    if part is None:
        return None
    try:
        return _path(root, row["id"], part).read_bytes()
    except FileNotFoundError:
        return None


def read_part(engine: Engine, root: Path, file_id: str, part: str) -> tuple[bytes, dict]:
    """The bytes of ``view``, ``thumb`` (a photo) or ``file`` (a file), with the row.
    LookupError when it is not there, or no longer."""
    row = get(engine, file_id)
    allowed = {"view": VIEW, "thumb": THUMB} if row["kind"] == PHOTO else {"file": ORIGINAL}
    if row["removed_at"] is not None or part not in allowed:
        raise LookupError(file_id)
    try:
        return _path(root, row["id"], allowed[part]).read_bytes(), row
    except FileNotFoundError as exc:
        raise LookupError(file_id) from exc


def remove(engine: Engine, root: Path, file_id: str) -> None:
    """Take a file away for good, in every message it stands in: its bytes, name and text. The
    messages show that a file was removed. LookupError when there is none."""
    row = get(engine, file_id)
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            delete(chat_file_use).where(
                chat_file_use.c.file_id == file_id, chat_file_use.c.message_id.is_(None)
            )
        )
        if not _drop_unused(conn, [file_id]):
            conn.execute(
                update(chat_file)
                .where(chat_file.c.id == file_id, chat_file.c.removed_at.is_(None))
                .values(removed_at=now, name=None, text=None)
            )
        if row["removed_at"] is None:
            _audit(conn, "chat.file.remove", row, now)
    drop(root, [row["id"]])


def leave_session(conn: Any, session_id: int) -> set[str]:
    """Inside the transaction that deletes a conversation: its files go, but for those that
    also stand in another one. Returns which, for ``drop`` once it is committed."""
    of_session = chat_file_use.c.session_id == session_id
    # In one statement: a file added at this moment is either in it or refused.
    left = delete(chat_file_use).where(of_session).returning(chat_file_use.c.file_id)
    ids = sorted(set(conn.scalars(left)))
    gone: set[str] = set()
    for start in range(0, len(ids), 500):
        gone |= _drop_unused(conn, ids[start : start + 500])
    return gone


def tidy(engine: Engine, root: Path) -> None:
    """Drop files that stand in no conversation, and those on disk that no kept file holds:
    of an upload, a removal or a deleted conversation that was cut off half-way. Younger ones
    may belong to an upload that writes now."""
    if not root.is_dir():
        return
    before = time.time() - LEFT_AFTER_S
    old = utc_now() - timedelta(seconds=LEFT_AFTER_S)
    with engine.begin() as conn:
        lost = list(
            conn.scalars(
                select(chat_file.c.id).where(
                    chat_file.c.created_at <= old,
                    chat_file.c.id.not_in(select(chat_file_use.c.file_id)),
                )
            )
        )
        for start in range(0, len(lost), 500):
            _drop_unused(conn, lost[start : start + 500])
    with engine.connect() as conn:
        live = set(conn.scalars(select(chat_file.c.id).where(chat_file.c.removed_at.is_(None))))
    for path in root.iterdir():
        owner = path.name.split(".", 1)[0]
        if not _ID.fullmatch(owner) or owner in live:
            continue
        try:
            if path.stat().st_mtime <= before:
                path.unlink()
        except FileNotFoundError:
            continue
        except OSError:
            log.warning("chat: a removed file could not be deleted")
