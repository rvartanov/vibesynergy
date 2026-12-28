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
discards it. Every refusal carries a ``code`` for the page to translate.

Extra sessions (#382 step 3c): ``GET /chat/sessions`` lists them (in use and archived, with
the always-present main chat as ``main``),
``POST /chat/sessions`` starts one, ``POST /chat/sessions/{id}/aside`` and ``/restore`` archive
one and bring it back; ``DELETE /chat/sessions/{id}`` deletes one for good (#464; the main
chat refuses with ``main``, a running answer with ``busy``). Every route above takes the session as
``session`` (a query parameter of a GET, ``session_id`` in a POST's body); without it, the
main session.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from vibesynergy import ai_view, i18n
from vibesynergy.coach_runner import chat as chat_runner
from vibesynergy.coach_runner import chat_known, full_ai, handler, runner, trigger_inbox
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import agent_events, chat_files
from vibesynergy.query import chat as chat_q
from vibesynergy.runtime import Runtime

SETTINGS_LINK = "#/coach/settings"


class NewMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = ""
    page: dict[str, str] | None = None
    # A function's form (#382 step 3b): {"function", "answers", "concept_id"?}.
    form: dict[str, Any] | None = None
    # An extra session (#382 step 3c); none: the main session.
    session_id: int | None = None
    # The photos and files in the message field that go with it (#1014), by id.
    files: list[str] = Field(default=[], max_length=chat_files.MAX_WAITING)
    # A button for a part the app shows by itself (#1053): its id in ``chat_known``.
    show: str | None = None


class FunctionStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    function: str
    concept_id: int | None = None
    session_id: int | None = None


class NewSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = ""


class FormFit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The form's answers now (#417): the option state of every field follows from them.
    answers: dict[str, Any] = {}
    # The answers the form showed before the athlete's own change: a single choice that his
    # change made not fit moves to the nearest that does (``functions.fit``). None: the form
    # just opened, nothing moves.
    before: dict[str, Any] | None = None


class ApplyConcept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The version the card showed: another one is refused (``changed``).
    version: str
    # The session the card is shown in (#382 step 3c); none: the main one.
    session_id: int | None = None


class SessionRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: int | None = None


# Refusals that are a conflict with the state, not a bad request.
CONFLICTS = ("set_aside", "elsewhere", "gone")


log = logging.getLogger(__name__)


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

    def _session(session: int | None, *, create: bool = False) -> dict[str, Any] | None:
        """The main session (``session`` None; made when ``create``) or that extra one.
        Raises LookupError for no such extra session."""
        if session is None:
            return chat_q.main_session(engine, create=create)
        found = chat_q.extra_session(engine, session)
        if found is None:
            raise LookupError(session)
        return found

    NO_SESSION = ("There is no such conversation.", 404, "no_session")

    def _agent_answers(main: bool) -> bool:
        """Whether the athlete's own AI agent answers the main conversation (#643): the chat
        task's handler is "Your own AI agent", or "Both" while the API coach cannot answer."""
        if not main:
            return False  # only the main conversation is answered over MCP
        cfg = runner_settings.load(rt)
        if (cfg.tasks.get(handler.CHAT) or {}).get("on") is False:
            return False
        mode = handler.of(cfg, handler.CHAT)
        return mode == handler.MCP or (
            mode == handler.BOTH and chat_runner.unavailable(rt) is not None
        )

    def _is_main(session_id: int | None) -> bool:
        if session_id is None:
            return True
        found = chat_q.get_session(engine, session_id)
        return bool(found and found["kind"] == chat_q.MAIN)

    def _record_due(message: dict[str, Any]) -> None:
        """The athlete's new message is a ``coach.due`` for task ``chat`` (ids only; the text
        is read with ``vibesynergy_chat_history``). The inbox would find it too, a moment
        later; this is the moment it is sent. Never raises: the message is stored."""
        try:
            now = utc_now()
            key = chat_q.reply_key(message["id"])
            agent_events.record_due(
                rt,
                [
                    {
                        "task": handler.CHAT,
                        "reason": trigger_inbox.REASON_CHAT,
                        "due_at": now.isoformat(),
                        "deadline": None,
                        "idempotency_key": key,
                        "run_key": key,
                        "for_date": now.astimezone(runner.zone(rt)).date().isoformat(),
                        "context": chat_q.due_context(message),
                    }
                ],
                now=now,
            )
        except Exception:
            log.exception("chat: recording the coach.due for a new message failed")

    @router.get("/chat")
    def chat_open(limit: int = chat_q.PAGE_SIZE, session: int | None = None) -> Any:
        """A session (the main one without ``session``): the newest messages, the answer
        that runs now (if any) and whether a turn can start (``state``: null, ``off`` or
        ``budget``)."""
        try:
            session_row = _session(session)
        except LookupError:
            return _error(*NO_SESSION)
        found: dict[str, Any] = {"messages": [], "has_more": False}
        running = None
        if session_row is not None:
            chat_runner.recover(engine, session_row["id"])
            found = chat_q.page(engine, session_row["id"], limit=limit)
            busy = chat_q.running(engine, session_row["id"])
            running = busy["id"] if busy else None
        agent = _agent_answers(_is_main(session))
        seen = session_row is not None and chat_q.waiting_seen(engine, session_row["id"])
        return {
            "data": {
                "state": None if agent else chat_runner.unavailable(rt),
                # The athlete's own AI agent answers here (#643): the page says so quietly
                # instead of the API coach's error.
                "agent": agent,
                # Whether the model that answers looks at pictures (#1014).
                "photos": agent
                or chat_runner.reads_pictures(rt, session_row["id"] if session_row else None),
                "seen": seen,
                # Full AI mode (#844) in the main chat: ``off``, ``active`` or ``away``.
                "full_ai": full_ai.status(rt, runner_settings.load(rt))["state"]
                if _is_main(session)
                else "off",
                "settings_link": SETTINGS_LINK,
                "session": chat_q.session_view(session_row) if session_row else None,
                "running": running,
                **found,
            }
        }

    @router.get("/chat/messages")
    def chat_messages(
        before: int | None = None, limit: int = chat_q.PAGE_SIZE, session: int | None = None
    ) -> Any:
        try:
            found = _session(session)
        except LookupError:
            return _error(*NO_SESSION)
        if found is None:
            return {"data": {"messages": [], "has_more": False}}
        return {"data": chat_q.page(engine, found["id"], before=before, limit=limit)}

    @router.get("/chat/news")
    def chat_news(after: int) -> dict[str, Any]:
        """For an open main chat that an AI agent answers (#844): what was written after
        ``after`` (a ``seq``), and whether the agent has picked up the last message."""
        found = _session(None)
        if found is None:
            return {"data": {"messages": [], "seen": False}}
        return {
            "data": {
                "messages": chat_q.newer(engine, found["id"], after),
                "seen": chat_q.waiting_seen(engine, found["id"]),
            }
        }

    @router.post("/chat/messages")
    def chat_send(body: NewMessage, lang: str | None = None) -> Any:
        try:
            shown = _shown(body, lang)
        except chat_q.Busy as exc:
            return _error(str(exc), 409, "busy")
        except chat_q.ChatError as exc:
            status = 404 if exc.code == "no_session" else 409 if exc.code in CONFLICTS else 400
            return _error(str(exc), status, exc.code, exc.values)
        if shown is not None:
            message, reply = chat_q.views(engine, list(shown))
            return {"data": {"message": message, "answer": reply}}
        # The plan form stays with the API coach (it builds a concept in a session of its own);
        # every other function's form goes to the agent like a message (#382, #643).
        own_plan = isinstance(body.form, dict) and body.form.get("function") == "plan"
        if not own_plan and _agent_answers(_is_main(body.session_id)):
            return _agent_send(body)
        try:
            user, answer = chat_runner.send(
                rt,
                body.text,
                body.page,
                form=body.form,
                session_id=body.session_id,
                files=body.files,
            )
        except chat_runner.ChatUnavailable as exc:
            return _error(UNAVAILABLE[exc.reason], 409, exc.reason)
        except chat_q.Busy as exc:
            return _error(str(exc), 409, "busy")
        except chat_q.ChatError as exc:
            status = 404 if exc.code == "no_session" else 409 if exc.code in CONFLICTS else 400
            return _error(str(exc), status, exc.code, exc.values)
        if _is_main(body.session_id) and handler.agent_handles(
            runner_settings.load(rt), handler.CHAT
        ):
            _record_due(user)  # "Both": the agent may answer too; the first answer wins
        message, reply = chat_q.views(engine, [user, answer])
        return {"data": {"message": message, "answer": reply}}

    def _shown(body: NewMessage, lang: str | None) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """A known part that is asked for by a button or in plain words, shown without a model
        (#1053). None: the message goes to the AI coach, as it does with a file or a form, and
        in a function, where the words can be an answer."""
        if body.form is not None or body.files:
            return None
        known = body.show or chat_known.asked(body.text)
        if known is None:
            return None
        session_row = chat_runner.session_for(engine, body.session_id)
        if chat_q.active_function(session_row) is not None:
            return None
        day = utc_now().astimezone(runner.zone(rt)).date()
        tr = i18n.translator(lang) if lang else i18n.for_settings(rt.settings)
        return chat_known.show(rt, session_row, known, body.text, body.page, day, tr)

    def _agent_send(body: NewMessage) -> Any:
        """The message of a conversation the athlete's own AI agent answers (#643): stored
        alone, recorded as a ``coach.due`` for task ``chat``, and no API turn starts. A
        function's form is checked and kept with it, as for the API coach; the agent reads
        it with ``vibesynergy_chat_function``."""
        try:
            kept, text = None, body.text
            if body.form is not None:
                kept, fallback = chat_runner.form_of(ai_view.runtime(rt), body.form)
                text = str(text or "").strip() or fallback
            session_row = chat_q.main_session(engine, create=True) or {}
            user = chat_q.start_message(
                engine, session_row["id"], text, body.page, form=kept, files=body.files
            )
        except chat_q.Busy as exc:
            return _error(str(exc), 409, "busy")
        except chat_q.ChatError as exc:
            status = 404 if exc.code == "no_session" else 409 if exc.code in CONFLICTS else 400
            return _error(str(exc), status, exc.code, exc.values)
        _record_due(user)
        message = chat_q.views(engine, [user])[0]
        return {"data": {"message": message, "answer": None, "agent": True}}

    # --- extra sessions (#382 step 3c) ----------------------------------------------------

    @router.get("/chat/sessions")
    def chat_sessions() -> dict[str, Any]:
        """The main chat and the extra sessions in use and those archived, last used first."""
        agent = _agent_answers(True)
        return {
            "data": {
                "state": None if agent else chat_runner.unavailable(rt),
                "agent": agent,
                "settings_link": SETTINGS_LINK,
                "main": chat_q.main_entry(engine),
                "sessions": chat_q.sessions(engine, aside=False),
                "aside": chat_q.sessions(engine, aside=True),
            }
        }

    @router.post("/chat/sessions")
    def chat_session_new(body: NewSession) -> dict[str, Any]:
        """Start an extra session; without a title its first message names it."""
        found = chat_q.new_session(engine, body.title)
        return {"data": {"session": {**chat_q.session_view(found), "messages": 0}}}

    def _aside(session_id: int, aside: bool) -> Any:
        try:
            found = chat_q.set_aside(engine, session_id, aside)
        except LookupError:
            return _error(*NO_SESSION)
        except chat_q.Busy as exc:
            return _error(str(exc), 409, "busy")
        return {"data": {"session": chat_q.session_view(found)}}

    @router.post("/chat/sessions/{session_id}/aside")
    def chat_session_aside(session_id: int) -> Any:
        """Archive an extra session: hidden from the list, restorable."""
        return _aside(session_id, True)

    @router.post("/chat/sessions/{session_id}/restore")
    def chat_session_restore(session_id: int) -> Any:
        """Bring an archived session back into the list."""
        return _aside(session_id, False)

    @router.delete("/chat/sessions/{session_id}")
    def chat_session_delete(session_id: int) -> Any:
        """Delete an extra session and its messages for good (the page asks first)."""
        try:
            files = chat_q.delete_session(engine, session_id)
        except LookupError:
            return _error(*NO_SESSION)
        except chat_q.Main as exc:
            return _error(str(exc), 409, "main")
        except chat_q.Busy as exc:
            return _error(str(exc), 409, "busy")
        chat_files.drop(chat_files.folder(rt.settings.data_dir), files)
        return {"data": {"deleted": session_id}}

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
                shown = chat_q.views(engine, [found])[0] if found else None
                yield _event("done", {"message": shown})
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
    def chat_function_form(function_id: str, session: int | None = None) -> Any:
        """A function's form: its fields with their choices and the prefill, whether a turn
        can start (``state``), and the concepts kept from the chat."""
        from vibesynergy.coach_runner import functions
        from vibesynergy.query import chat_results

        try:
            found = functions.form(rt, function_id, _today())
        except functions.FormError as exc:
            return _error(str(exc), 404, "no_function")
        try:
            session_row = _session(session)
        except LookupError:
            return _error(*NO_SESSION)
        return {
            "data": {
                **found,
                "state": chat_runner.unavailable(rt),
                "settings_link": SETTINGS_LINK,
                "active": chat_q.active_function(session_row) if session_row else None,
                "kept": chat_results.kept(engine),
            }
        }

    @router.post("/chat/functions/{function_id}/fit")
    def chat_function_fit(function_id: str, body: FormFit) -> Any:
        """The option state of a function's whole form for its answers now (#417): per field
        whether it is asked, per option that does not fit why, and the answers cleared
        because an earlier one changed (after his own change: where they moved to). No model
        call; nothing is stored."""
        from vibesynergy.coach_runner import functions

        try:
            fn = functions.get(function_id)
        except functions.FormError as exc:
            return _error(str(exc), 404, "no_function")
        day = _today()
        return {"data": functions.fit(fn, fn.form(rt, day), body.answers, day, body.before)}

    @router.post("/chat/functions/{function_id}/settings")
    def chat_function_settings(function_id: str, body: FormFit) -> Any:
        """The builder settings a function's answers stand for (#433): what the plan form
        makes without an AI coach, shown as a preview the athlete carries out or keeps as a
        draft. The answers are checked as on sending; nothing is stored."""
        from vibesynergy.coach_runner import functions
        from vibesynergy.query import chat_results, plan_builder

        try:
            fn = functions.get(function_id)
        except functions.FormError as exc:
            return _error(str(exc), 404, "no_function")
        day = _today()
        try:
            answers = functions.clean_answers(fn, body.answers, fn.form(rt, day), day)
        except functions.FormError as exc:
            return _error(str(exc), 400, "form", {"cleared": exc.cleared})
        stored = plan_builder.chosen_settings(rt.settings.data_dir)
        change = chat_results.settings_change(answers, stored, chat_results.own_races(engine, day))
        return {"data": {"settings": change}}

    @router.post("/chat/function")
    def chat_function_start(body: FunctionStart) -> Any:
        """Make a function active in a session (the main one without ``session_id``), on a
        concept kept before (to show it again and answer it in words): the athlete's own
        act. No model call."""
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
                return _error("This concept was applied or discarded already.", 409, "not_open")
        try:
            session = _session(body.session_id, create=True) or {}
        except LookupError:
            return _error(*NO_SESSION)
        if session.get("set_aside_at") is not None:
            return _error("This conversation is archived: bring it back first.", 409, "set_aside")
        if chat_q.running(engine, session["id"]) is not None:
            return _error("The AI coach is still answering your previous message.", 409, "busy")
        # The function rests on the concept's own request message, so writing into it and
        # answering a question form work as when it was made.
        number = str(found.get("request_ref") or "").partition(":")[2]
        message_id = int(number) if number.isdigit() else None
        try:  # refused when the concept is open in another session (one transaction)
            state = chat_q.set_function(
                engine,
                session["id"],
                fn.id,
                message_id=message_id,
                concept_id=body.concept_id,
                by=chat_q.BY_ATHLETE,
            )
        except chat_q.Elsewhere as exc:
            return _error(str(exc), 409, exc.code)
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
        entry, notice and undo), the version his card showed. ``session_id``: the session the
        card is shown in (else the main one); never while the AI coach answers there."""
        from vibesynergy.query import chat_results

        day = _today()
        try:
            session_row = _session(body.session_id)
        except LookupError:
            return _error(*NO_SESSION)
        try:
            done = chat_results.apply(
                rt,
                concept_id,
                today=day,
                horizon_end=_horizon_end(day),
                session_id=session_row["id"] if session_row else None,
                shown=body.version,
            )
        except LookupError:
            return _error("There is no such concept.", 404, "no_concept")
        except chat_results.ResultError as exc:
            return _error(str(exc), 409, exc.code)
        except ValueError as exc:
            return _error(str(exc), 409, "not_open")
        return {"data": done}

    def _answer(action, concept_id: int, session: int | None) -> Any:
        from vibesynergy.query import chat_results

        try:
            session_row = _session(session)
        except LookupError:
            return _error(*NO_SESSION)
        try:
            done = action(engine, concept_id, session_id=session_row["id"] if session_row else None)
        except LookupError:
            return _error("There is no such concept.", 404, "no_concept")
        except chat_results.ResultError as exc:
            return _error(str(exc), 409, exc.code)
        except ValueError as exc:
            return _error(str(exc), 409, "not_open")
        return {"data": {"concept": done}}

    @router.post("/chat/concepts/{concept_id}/keep")
    def chat_concept_keep(concept_id: int, body: SessionRef | None = None) -> Any:
        """Concept: keep it for later; nothing changes in the plan."""
        from vibesynergy.query import chat_results

        return _answer(chat_results.keep, concept_id, body.session_id if body else None)

    @router.post("/chat/concepts/{concept_id}/discard")
    def chat_concept_discard(concept_id: int, body: SessionRef | None = None) -> Any:
        """Discard: the concept is closed; nothing changes in the plan."""
        from vibesynergy.query import chat_results

        return _answer(chat_results.set_aside, concept_id, body.session_id if body else None)

    return router
