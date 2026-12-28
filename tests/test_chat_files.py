"""Photos and files in the chat (#1014): what is kept, what is refused, and that removing means
gone. Made-up files only."""

from __future__ import annotations

import io
import os
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_files as att
from vibesynergy.runtime import Runtime
from vibesynergy.store.schema import audit_log, chat_file, chat_file_use

HOST = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{HOST}:8447"}
PDF = b"%PDF-1.7\nmade up"
URL = "/api/chat/files"
FIELD = "/api/chat/waiting-files"


def photo(size=(3000, 2000), fmt="JPEG", place=True) -> bytes:
    out = io.BytesIO()
    exif = Image.Exif()
    if place:
        exif[0x010F] = "Example camera"
        exif.get_ifd(0x8825)[1] = "N"
    Image.new("RGB", size, (90, 120, 60)).save(out, fmt, exif=exif)
    return out.getvalue()


@pytest.fixture
def rt(runtime):
    rt = Runtime.open(replace(runtime.settings, server={"public_url": f"https://{HOST}"}))
    yield rt
    rt.close()


@pytest.fixture
def web(rt):
    return TestClient(create_portal_app(rt), base_url=f"https://{HOST}:8447", headers=WRITE)


def files(rt) -> list[str]:
    root = att.folder(rt.settings.data_dir)
    return sorted(p.name for p in root.iterdir()) if root.is_dir() else []


def post(web, data, name="board.jpg", session=None, pages=(), **fields):
    parts = [("file", (name, data)), *(("pages", (f"{i}.jpg", p)) for i, p in enumerate(pages))]
    return web.post(URL, params={"session": session} if session else {}, files=parts, data=fields)


def sent(rt, file_id: str, session: int | None = None) -> None:
    """As if the message was sent with it."""
    where = session or chat_q.main_session(rt.engine)["id"]
    message = chat_q.start_message(rt.engine, where, "Past dit?")
    with rt.engine.begin() as conn:
        conn.execute(
            update(chat_file_use)
            .where(chat_file_use.c.file_id == file_id, chat_file_use.c.session_id == where)
            .where(chat_file_use.c.message_id.is_(None))
            .values(message_id=message["id"])
        )


def waiting(web, **params) -> list[str]:
    return [f["id"] for f in web.get(FIELD, params=params).json()["data"]["files"]]


def kept(web) -> list[str]:
    return [f["id"] for f in web.get(URL).json()["data"]["files"]]


def test_a_photo_waits_in_the_message_field_without_place_or_camera(rt, web) -> None:
    found = post(web, photo()).json()["data"]["file"]
    assert (found["kind"], found["name"], found["removed"]) == ("photo", "board.jpg", False)
    assert waiting(web) == [found["id"]] and kept(web) == []
    assert files(rt) == [f"{found['id']}.thumb.jpg", f"{found['id']}.view.jpg"]
    for part in ("view", "thumb"):
        got = web.get(f"{URL}/{found['id']}/{part}")
        assert got.headers["content-type"] == "image/jpeg"
        assert "no-store" in got.headers["cache-control"]
        with Image.open(io.BytesIO(got.content)) as img:
            assert not img.getexif() and max(img.size) < 3000
    root = att.folder(rt.settings.data_dir)
    assert root.stat().st_mode & 0o777 == 0o700
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in root.iterdir())


def test_a_pdf_keeps_its_words_or_the_pages_of_a_scan(rt, web) -> None:
    words = post(web, PDF, "rooster.pdf", text="Dinsdag 17:00").json()["data"]["file"]
    assert words["pages"] is None and "text" not in words
    assert att.get(rt.engine, words["id"])["text"] == "Dinsdag 17:00"
    got = web.get(f"{URL}/{words['id']}/file")
    assert got.content == PDF and "rooster.pdf" in got.headers["content-disposition"]
    assert got.headers["content-disposition"].startswith("attachment")
    scan = post(web, PDF, "scan.pdf", pages=[photo(), photo()]).json()["data"]["file"]
    assert scan["pages"] == 2
    assert f"{scan['id']}.page-02.jpg" in files(rt)


def test_a_csv_or_text_file_is_read_here(rt, web) -> None:
    found = post(web, "dag;uren\nma;1,5\n".encode("cp1252"), "week.csv").json()["data"]
    row = att.get(rt.engine, found["file"]["id"])
    assert (row["content_type"], row["text"]) == ("text/csv", "dag;uren\nma;1,5")


@pytest.mark.parametrize(
    ("data", "name", "code"),
    [
        (b"", "leeg.txt", "empty"),
        (b" \n", "leeg.txt", "empty"),
        (b"\x00\x01\x02\x03binary", "x.bin", "kind"),
        (b"\xff\xd8\xffnot a photo", "x.jpg", "unreadable"),
        (b"\x00\x00\x00\x18ftypheic....", "x.heic", "unreadable"),
        (PDF, "scan.pdf", "unreadable"),
        (b"a" * (att.MAX_TEXT + 1), "lang.txt", "too_long"),
    ],
)
def test_what_cannot_be_read_is_refused_and_leaves_nothing(rt, web, data, name, code) -> None:
    got = post(web, data, name)
    assert (got.status_code, got.json()["code"]) == (400, code)
    assert files(rt) == [] and waiting(web) == []


def test_a_message_field_takes_a_few_at_most(rt, web, monkeypatch) -> None:
    monkeypatch.setattr(att, "MAX_WAITING", 1)
    first = post(web, b"een", "a.txt").json()["data"]["file"]
    assert post(web, b"twee", "b.txt").json()["code"] == "too_many"
    assert files(rt) == [f"{first['id']}.file"]


def test_taking_it_out_before_sending_leaves_nothing(rt, web) -> None:
    found = post(web, photo()).json()["data"]["file"]
    assert web.delete(f"{FIELD}/{found['id']}").json()["data"]["files"] == []
    assert files(rt) == [] and web.get(f"{URL}/{found['id']}/view").status_code == 404
    assert web.delete(f"{FIELD}/{found['id']}").status_code == 200  # again is fine


def test_a_sent_file_is_listed_and_can_go_in_a_message_again(rt, web) -> None:
    found = post(web, b"een", "a.txt").json()["data"]["file"]["id"]
    sent(rt, found)
    assert waiting(web) == [] and kept(web) == [found]
    assert web.put(f"{FIELD}/{found}").status_code == 200
    assert web.put(f"{FIELD}/{found}").status_code == 200
    assert waiting(web) == [found]
    # Out of the field again: it still stands in the first message.
    web.delete(f"{FIELD}/{found}")
    assert waiting(web) == [] and kept(web) == [found] and files(rt) == [f"{found}.file"]
    assert web.put(f"{FIELD}/cfl_{'0' * 32}").status_code == 404


def test_removing_a_sent_one_deletes_its_bytes_name_and_text(rt, web) -> None:
    found = post(web, PDF, "rooster.pdf", text="Dinsdag 17:00").json()["data"]["file"]["id"]
    sent(rt, found)
    web.put(f"{FIELD}/{found}")
    assert web.delete(f"{URL}/{found}").status_code == 200
    row = att.get(rt.engine, found)
    assert row["removed_at"] and row["name"] is None and row["text"] is None
    assert files(rt) == [] and kept(web) == [] and waiting(web) == []
    assert web.get(f"{URL}/{found}/file").status_code == 404
    assert web.put(f"{FIELD}/{found}").status_code == 404
    assert web.delete(f"{URL}/cfl_{'0' * 32}").status_code == 404


def test_deleting_a_conversation_deletes_files_that_stand_nowhere_else(rt, web) -> None:
    extra = chat_q.new_session(rt.engine, "Vakantie")["id"]
    mine = post(web, b"hier", "a.txt").json()["data"]["file"]["id"]
    sent(rt, mine)
    web.put(f"{FIELD}/{mine}", params={"session": extra})
    sent(rt, mine, extra)
    other = post(web, b"daar", "b.txt", session=extra).json()["data"]["file"]["id"]
    sent(rt, other, extra)
    last = post(web, b"nog een", "c.txt", session=extra).json()["data"]["file"]["id"]
    assert waiting(web, session=extra) == [last] and waiting(web) == []
    assert web.delete(f"/api/chat/sessions/{extra}").status_code == 200
    assert files(rt) == [f"{mine}.file"] and kept(web) == [mine]
    assert web.get(FIELD, params={"session": extra}).json()["code"] == "no_session"


def test_housekeeping_drops_old_files_that_nothing_holds(rt, web) -> None:
    mine = post(web, b"een", "a.txt").json()["data"]["file"]["id"]
    root = att.folder(rt.settings.data_dir)
    old, new, foreign = (
        root / name for name in (f"cfl_{'a' * 32}.file", f"cfl_{'b' * 32}.file", "keep.txt")
    )
    for path in (old, new, foreign):
        path.write_bytes(b"x")
    for path in (old, foreign, root / f"{mine}.file"):
        os.utime(path, (0, 0))
    att.tidy(rt.engine, root)
    assert not old.exists() and new.exists() and foreign.exists()
    assert (root / f"{mine}.file").exists()


def test_a_page_with_too_many_pixels_is_refused(rt, web, monkeypatch) -> None:
    monkeypatch.setattr(att, "MAX_PAGE_PIXELS", 100)
    assert post(web, PDF, "scan.pdf", pages=[photo()]).json()["code"] == "too_large"
    monkeypatch.setattr(att.Image, "MAX_IMAGE_PIXELS", 10)  # Pillow's own limit
    assert post(web, PDF, "scan.pdf", pages=[photo()]).json()["code"] == "too_large"
    assert files(rt) == []


def test_a_removed_file_does_not_come_back_and_a_deleted_conversation_is_no_error(rt, web) -> None:
    found = post(web, b"een", "a.txt").json()["data"]["file"]["id"]
    root = att.folder(rt.settings.data_dir)
    with pytest.raises(LookupError):
        att.put_in(rt.engine, 999, found)
    with pytest.raises(LookupError):
        att.add(rt.engine, root, 999, b"twee", name="b.txt")
    assert files(rt) == [f"{found}.file"]


def test_a_failed_write_does_not_log_what_it_carried(rt) -> None:
    with pytest.raises(IntegrityError) as failed, rt.engine.begin() as conn:
        conn.execute(chat_file.insert().values(id="x", name="geheim.pdf", text="geheim plan"))
    assert "geheim" not in str(failed.value)


def test_no_name_or_text_in_the_audit_log_and_nothing_on_a_share_link(rt, web) -> None:
    found = post(web, b"geheim plan", "geheim.txt").json()["data"]["file"]
    web.delete(f"{URL}/{found['id']}")
    with rt.engine.connect() as conn:
        lines = conn.execute(select(audit_log)).mappings().all()
    ours = [r for r in lines if r["action"].startswith("chat.file.")]
    assert [r["action"] for r in ours] == ["chat.file.add", "chat.file.remove"]
    assert "geheim" not in str(ours)
    share = TestClient(create_portal_app(rt, share_mode=True), base_url=f"https://{HOST}:8447")
    assert share.get(URL).status_code == 404


def test_names_are_one_line_without_a_folder() -> None:
    assert att.clean_name("C:\\map\\rooster\n1.pdf") == "rooster 1.pdf"
    assert att.clean_name("../../x.csv") == "x.csv"
    long = att.clean_name("a" * 300 + ".pdf")
    assert long is not None and len(long) == att.NAME_CHARS and long.endswith("….pdf")
    assert att.clean_name("  ") is None


def test_housekeeping_drops_a_file_that_stands_in_no_conversation(rt, web) -> None:
    lost, mine = (post(web, b, "a.txt").json()["data"]["file"]["id"] for b in (b"een", b"twee"))
    with rt.engine.begin() as conn:
        conn.execute(delete(chat_file_use).where(chat_file_use.c.file_id == lost))
        conn.execute(update(chat_file).values(created_at=datetime(2020, 1, 1, tzinfo=UTC)))
    root = att.folder(rt.settings.data_dir)
    for path in root.iterdir():
        os.utime(path, (0, 0))
    att.tidy(rt.engine, root)
    assert not (root / f"{lost}.file").exists() and (root / f"{mine}.file").exists()
    with rt.engine.connect() as conn:
        assert set(conn.scalars(select(chat_file.c.id))) == {mine}


def test_the_stored_end_of_an_answer_shows_its_files(rt, web) -> None:
    main = chat_q.main_session(rt.engine)["id"]
    user = chat_q.start_message(rt.engine, main, "Maak een lijst")
    day = user["created_at"].date()
    key = chat_q.reply_key(user["id"])
    out = chat_q.agent_reply(rt.engine, user["id"], "Klaar", key=key, author="a", day=day)
    ident = out["message"]["id"]
    made = att.compose("lijst.txt", text="een")
    att.make(rt.engine, att.folder(rt.settings.data_dir), main, ident, made, labs=False)
    told = web.get(f"/api/chat/messages/{ident}/stream").text
    assert "lijst.txt" in told


def test_an_upgrade_that_stopped_half_way_still_gets_its_indexes(tmp_path) -> None:
    """SQLite keeps a table when the process ends right after making it."""
    from vibesynergy.store import db

    engine = db.create_db_engine(tmp_path / "half.db")
    db.upgrade(engine)
    with engine.begin() as conn:
        for index in ("ix_chat_file_use_file_id", "uq_chat_file_use_waiting"):
            conn.exec_driver_sql(f"DROP INDEX {index}")
        conn.exec_driver_sql("UPDATE alembic_version SET version_num = '0117'")
    db.upgrade(engine)
    with engine.connect() as conn:
        found = {r[1] for r in conn.exec_driver_sql("PRAGMA index_list(chat_file_use)")}
    assert {"ix_chat_file_use_file_id", "uq_chat_file_use_waiting"} <= found
