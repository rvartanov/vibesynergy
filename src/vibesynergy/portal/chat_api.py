"""The chat with the AI coach (#382 step 3a): the main session, as the portal reaches it.

``GET /chat`` opens it (the newest messages and whether a turn runs), ``GET /chat/messages``
pages back, ``POST /chat/messages`` sends a message and starts the AI coach's turn, ``GET
/chat/messages/{id}/stream`` follows that turn as server-sent events (``reset``, ``delta``,
``tool``, ``tool_done``, ``done``) and ``POST /chat/messages/{id}/stop`` ends it. Errors are
plain English (or a ``code``) for the page to translate; the text is never logged.

Functions (#382 step 3b): ``GET /chat/functions/{id}`` gives a function's form (its fields
with their choices and the prefill) and whether a turn can start; a message sent with
``form`` makes that function active; ``POST /chat/functions/{id}/fit`` gives the option state of
the whole form for its answers now (#417). ``POST /chat/function`` makes one active on a concept
kept before (to show it again). ``GET /chat/concepts/{id}`` is a concept's preview card,
``POST /chat/concepts/{id}/apply`` applies it (Doorvoeren: the athlete himself, one plan
revision with undo; only the version the card showed, never while the AI coach answers),
``POST /chat/concepts/{id}/keep`` keeps it (Concept) and ``POST /chat/concepts/{id}/discard``
sets it aside. Every refusal carries a ``code`` for the page to translate.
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

    text: str = ""
    page: dict[str, str] | None = None
    # A function's form (#382 step 3b): {"function", "answers", "concept_id"?}.
    form: dict[str, Any] | None = None


class FunctionStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    function: str
    concept_id: int | None = None


class FormFit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The form's answers now (#417): the option state of every field follows from them.
    answers: dict[str, Any] = {}


class ApplyConcept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The version the card showed: another one is refused (``changed``).
    version: str


def _error(
    message: str,
    status: int = 400,
    code: str | None = None,
    values: dict[str, Any] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {"error": message}
    if code:
        body["code"] = code
    if values:
        body["values"] = values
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
            user, answer = chat_runner.send(rt, body.text, body.page, form=body.form)
        except chat_runner.ChatUnavailable as exc:
            return _error(UNAVAILABLE[exc.reason], 409, exc.reason)
        except chat_q.Busy as exc:
            return _error(str(exc), 409, "busy")
        except chat_q.ChatError as exc:
            return _error(str(exc), 400, exc.code, exc.values)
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

    # --- functions (#382 step 3b) ---------------------------------------------------------

    def _today():
        from vibesynergy.coach_runner import runner

        return chat_runner.utc_now().astimezone(runner.zone(rt)).date()

    def _horizon_end(day):
        from vibesynergy.query import horizon

        return horizon.window(rt.settings.data_dir, day)[1]

    @router.get("/chat/functions/{function_id}")
    def chat_function_form(function_id: str) -> Any:
        """A function's form: its fields with their choices and the prefill, whether a turn
        can start (``state``), and the concepts kept from the chat."""
        from vibesynergy.coach_runner import functions
        from vibesynergy.query import chat_results

        try:
            found = functions.form(rt, function_id, _today())
        except functions.FormError as exc:
            return _error(str(exc), 404, "no_function")
        session = chat_q.main_session(engine, create=False)
        return {
            "data": {
                **found,
                "state": chat_runner.unavailable(rt),
                "settings_link": SETTINGS_LINK,
                "active": chat_q.active_function(session) if session else None,
                "kept": chat_results.kept(engine),
            }
        }

    @router.post("/chat/functions/{function_id}/fit")
    def chat_function_fit(function_id: str, body: FormFit) -> Any:
        """The option state of a function's whole form for its answers now (#417): per field
        whether it is asked, per option that does not fit why, and the answers cleared
        because an earlier one changed. No model call; nothing is stored."""
        from vibesynergy.coach_runner import functions

        try:
            fn = functions.get(function_id)
        except functions.FormError as exc:
            return _error(str(exc), 404, "no_function")
        day = _today()
        return {"data": functions.fit(fn, fn.form(rt, day), body.answers, day)}

    @router.post("/chat/function")
    def chat_function_start(body: FunctionStart) -> Any:
        """Make a function active in the main session, on a concept kept before (to show it
        again and answer it in words): the athlete's own act. No model call."""
        from vibesynergy.coach_runner import functions
        from vibesynergy.query import chat_results, plan_concepts

        try:
            fn = functions.get(body.function)
        except functions.FormError as exc:
            return _error(str(exc), 404, "no_function")
        found: dict[str, Any] = {}
        if body.concept_id is not None:
            try:
                found = plan_concepts.get(engine, body.concept_id)
            except LookupError:
                return _error("There is no such concept.", 404, "no_concept")
            if not chat_results.made_in_chat(found):
                return _error("There is no such concept.", 404, "no_concept")
            if found["status"] != plan_concepts.OPEN:
                return _error("This concept was applied or set aside already.", 409, "not_open")
        session = chat_q.main_session(engine) or {}
        if chat_q.running(engine, session["id"]) is not None:
            return _error("The AI coach is still answering your previous message.", 409, "busy")
        # The function rests on the concept's own request message, so writing into it and
        # answering a question form work as when it was made.
        number = str(found.get("request_ref") or "").partition(":")[2]
        message_id = int(number) if number.isdigit() else None
        state = chat_q.set_function(
            engine,
            session["id"],
            fn.id,
            message_id=message_id,
            concept_id=body.concept_id,
            by=chat_q.BY_ATHLETE,
        )
        return {"data": {"active": state}}

    @router.get("/chat/concepts/{concept_id}")
    def chat_concept(concept_id: int) -> Any:
        """The preview card of a concept made in the chat."""
        from vibesynergy.query import chat_results

        day = _today()
        try:
            card = chat_results.concept_card(
                engine, rt.settings.data_dir, concept_id, today=day, horizon_end=_horizon_end(day)
            )
        except LookupError:
            return _error("There is no such concept.", 404, "no_concept")
        return {"data": {"concept": card}}

    @router.post("/chat/concepts/{concept_id}/apply")
    def chat_concept_apply(concept_id: int, body: ApplyConcept) -> Any:
        """Doorvoeren: the athlete applies the concept himself (one plan revision, with its
        entry, notice and undo), the version his card showed."""
        from vibesynergy.query import chat_results

        day = _today()
        session = chat_q.main_session(engine, create=False)
        try:
            done = chat_results.apply(
                rt,
                concept_id,
                today=day,
                horizon_end=_horizon_end(day),
                session_id=session["id"] if session else None,
                shown=body.version,
            )
        except LookupError:
            return _error("There is no such concept.", 404, "no_concept")
        except chat_results.ResultError as exc:
            return _error(str(exc), 409, exc.code)
        except ValueError as exc:
            return _error(str(exc), 409, "not_open")
        return {"data": done}

    def _answer(action, concept_id: int) -> Any:
        from vibesynergy.query import chat_results

        session = chat_q.main_session(engine, create=False)
        try:
            done = action(engine, concept_id, session_id=session["id"] if session else None)
        except LookupError:
            return _error("There is no such concept.", 404, "no_concept")
        except chat_results.ResultError as exc:
            return _error(str(exc), 409, exc.code)
        except ValueError as exc:
            return _error(str(exc), 409, "not_open")
        return {"data": {"concept": done}}

    @router.post("/chat/concepts/{concept_id}/keep")
    def chat_concept_keep(concept_id: int) -> Any:
        """Concept: keep it for later; nothing changes in the plan."""
        from vibesynergy.query import chat_results

        return _answer(chat_results.keep, concept_id)

    @router.post("/chat/concepts/{concept_id}/discard")
    def chat_concept_discard(concept_id: int) -> Any:
        """Set aside: the concept is discarded; nothing changes in the plan."""
        from vibesynergy.query import chat_results

        return _answer(chat_results.set_aside, concept_id)

    return router
