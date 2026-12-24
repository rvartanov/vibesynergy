"""The portal's API for photos and files in the chat (#1014, ``query.chat_files``).

``POST /chat/files`` keeps one and puts it in the message field (multipart: ``file``, and for a
PDF what the browser read of it, ``text`` or ``pages``). ``GET /chat/files`` lists those sent or
made in any conversation, ``GET /chat/files/{id}/{part}`` gives a picture or the file and
``DELETE /chat/files/{id}`` removes one everywhere. ``GET /chat/waiting-files`` gives what stands
in the message field; ``PUT`` and ``DELETE /chat/waiting-files/{id}`` put a kept file in it and
take one out. ``session`` is an extra session's id; without it the main one. Never part of a
share link.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from vibesynergy.query import chat as chat_q
from vibesynergy.query import chat_files
from vibesynergy.runtime import Runtime

# A photo or PDF with the pages of a scan next to it.
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def _error(message: str, status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message, "code": code})


def build_chat_files_router(rt: Runtime) -> APIRouter:
    router = APIRouter()
    engine = rt.engine
    root = chat_files.folder(rt.settings.data_dir)

    def _session_id(session: int | None, *, create: bool = False) -> int | None:
        if session is None:
            found = chat_q.main_session(engine, create=create)
            return found["id"] if found else None
        found = chat_q.extra_session(engine, session)
        if found is None:
            raise LookupError(session)
        return found["id"]

    def _no_session() -> JSONResponse:
        return _error("There is no such conversation.", 404, "no_session")

    def _gone() -> JSONResponse:
        return _error("This file is no longer there.", 404, "gone")

    @router.get("/chat/files")
    def files_kept() -> dict[str, Any]:
        return {"data": {"files": chat_files.kept(engine)}}

    @router.get("/chat/waiting-files")
    def files_waiting(session: int | None = None) -> Any:
        try:
            session_id = _session_id(session)
        except LookupError:
            return _no_session()
        return {"data": {"files": chat_files.waiting(engine, session_id) if session_id else []}}

    @router.put("/chat/waiting-files/{file_id}")
    def file_put_in(file_id: str, session: int | None = None) -> Any:
        try:
            session_id = _session_id(session, create=True) or 0
        except LookupError:
            return _no_session()
        try:
            chat_files.put_in(engine, session_id, file_id)
        except LookupError:
            return _gone()
        except chat_files.Refused as exc:
            return _error(str(exc), 400, exc.code)
        return {"data": {"files": chat_files.waiting(engine, session_id)}}

    @router.delete("/chat/waiting-files/{file_id}")
    def file_take_out(file_id: str, session: int | None = None) -> Any:
        try:
            session_id = _session_id(session)
        except LookupError:
            return _no_session()
        if session_id is None:
            return {"data": {"files": []}}
        chat_files.take_out(engine, root, session_id, file_id)
        return {"data": {"files": chat_files.waiting(engine, session_id)}}

    @router.post("/chat/files")
    async def file_add(request: Request, session: int | None = None) -> Any:
        from starlette.datastructures import UploadFile

        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return _error("The upload has no length.", 411, "no_length")
        if int(length) > MAX_UPLOAD_BYTES:
            return _error("This file is too large.", 413, "too_large")
        async with request.form(
            max_files=chat_files.MAX_PAGES + 2,
            max_part_size=4 * chat_files.MAX_TEXT + 1024,
        ) as form:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                return _error("Choose a file first.", 400, "empty")
            data = await upload.read()
            pages = [await p.read() for p in form.getlist("pages") if isinstance(p, UploadFile)]
            text = form.get("text")
            name = upload.filename

        def keep() -> dict[str, Any]:
            return chat_files.add(
                engine,
                root,
                _session_id(session, create=True) or 0,
                data,
                name=name,
                text=text if isinstance(text, str) else None,
                pages=pages,
            )

        try:
            return {"data": {"file": await run_in_threadpool(keep)}}
        except LookupError:
            return _no_session()
        except chat_files.Refused as exc:
            return _error(str(exc), 413 if exc.code == "too_large" else 400, exc.code)

    @router.get("/chat/files/{file_id}/{part}")
    def file_part(file_id: str, part: str) -> Response:
        try:
            data, row = chat_files.read_part(engine, root, file_id, part)
        except LookupError:
            return _gone()
        # Not kept by the browser: a removed one is gone there too.
        headers = {"cache-control": "private, no-store", "x-content-type-options": "nosniff"}
        if part == "file":
            headers["content-disposition"] = (
                f"attachment; filename*=UTF-8''{quote(row['name'] or 'file', safe='')}"
            )
        # A text file is in the encoding it came in: no type that would claim another one.
        kind = row["content_type"]
        if kind.startswith("text/"):
            kind = "application/octet-stream"
        return Response(data, media_type=kind, headers=headers)

    @router.delete("/chat/files/{file_id}")
    def file_remove(file_id: str) -> Any:
        try:
            chat_files.remove(engine, root, file_id)
        except LookupError:
            return _gone()
        return {"data": {"removed": file_id}}

    return router
