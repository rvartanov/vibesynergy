"""The chat with the AI coach (#382 step 3a): the main session, as the portal reaches it.

``GET /chat`` opens it (the newest messages and whether a turn runs), ``GET /chat/messages``
pages back, ``POST /chat/messages`` sends a message and starts the AI coach's turn, ``GET
/chat/messages/{id}/stream`` follows that turn as server-sent events (``reset``, ``delta``,
``tool``, ``tool_done``, ``done``) and ``POST /chat/messages/{id}/stop`` ends it. Errors are
plain English (or a ``code``) for the page to translate; the text is never logged.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from vibesynergy.coach_runner import chat as chat_runner
from vibesynergy.query import chat as chat_q
from vibesynergy.runtime import Runtime

SETTINGS_LINK = "#/coach/settings"


class NewMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    page: dict[str, str] | None = None


def _error(message: str, status: int = 400, code: str | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": message}
    if code:
        body["code"] = code
    return JSONResponse(status_code=status, content=body)


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


UNAVAILABLE = {
    "off": "An AI coach is needed for the chat.",
    "budget": "The AI coach reached its monthly limit.",
}


def build_chat_router(rt: Runtime) -> APIRouter:
    router = APIRouter()
    engine = rt.engine

    @router.get("/chat")
    def chat_open(limit: int = chat_q.PAGE_SIZE) -> dict[str, Any]:
        """The main session: the newest messages, the answer that runs now (if any) and
        whether a turn can start (``state``: null, ``off`` or ``budget``)."""
        session = chat_q.main_session(engine, create=False)
        found: dict[str, Any] = {"messages": [], "has_more": False}
        running = None
        if session is not None:
            chat_runner.recover(engine, session["id"])
            found = chat_q.page(engine, session["id"], limit=limit)
            busy = chat_q.running(engine, session["id"])
            running = busy["id"] if busy else None
        return {
            "data": {
                "state": chat_runner.unavailable(rt),
                "settings_link": SETTINGS_LINK,
                "session": chat_q.session_view(session) if session else None,
                "running": running,
                **found,
            }
        }

    @router.get("/chat/messages")
    def chat_messages(before: int | None = None, limit: int = chat_q.PAGE_SIZE) -> Any:
        session = chat_q.main_session(engine, create=False)
        if session is None:
            return {"data": {"messages": [], "has_more": False}}
        return {"data": chat_q.page(engine, session["id"], before=before, limit=limit)}

    @router.post("/chat/messages")
    def chat_send(body: NewMessage) -> Any:
        try:
            user, answer = chat_runner.send(rt, body.text, body.page)
        except chat_runner.ChatUnavailable as exc:
            return _error(UNAVAILABLE[exc.reason], 409, exc.reason)
        except chat_q.Busy as exc:
            return _error(str(exc), 409, "busy")
        except chat_q.ChatError as exc:
            return _error(str(exc))
        return {
            "data": {"message": chat_q.message_view(user), "answer": chat_q.message_view(answer)}
        }

    @router.get("/chat/messages/{message_id}/stream")
    def chat_stream(message_id: int) -> Any:
        row = chat_q.get_message(engine, message_id)
        if row is None or row["role"] != chat_q.ASSISTANT:
            return _error("No such answer.", 404)

        def events() -> Iterator[str]:
            # Every connection starts from the beginning of the turn: the page draws the
            # answer again from ``reset`` (a reconnect does not double the text).
            yield "retry: 3000\n\n"
            yield _event("reset", {"id": message_id})
            lane = chat_runner.lane_for(message_id)
            if lane is None:
                # Over: stored as it ended (or cut off by a restart, then marked so).
                chat_runner.recover(engine, row["session_id"])
                found = chat_q.get_message(engine, message_id)
                yield _event("done", {"message": chat_q.message_view(found) if found else None})
                return
            for item in lane.follow():
                if item is None:
                    yield ": still working\n\n"
                    continue
                name, data = item
                yield _event(name, data)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"cache-control": "no-store", "x-accel-buffering": "no"},
        )

    @router.post("/chat/messages/{message_id}/stop")
    def chat_stop(message_id: int) -> dict[str, Any]:
        return {"data": {"stopping": chat_runner.stop(message_id)}}

    return router
