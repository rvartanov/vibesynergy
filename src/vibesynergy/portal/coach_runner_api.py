"""Coach → Settings → Coach via API, and replies to coach reports.

The API key is write-only: the page sends it once and only ever gets ``api_key_set`` back.
Errors are plain English sentences the page translates; they never include the key.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict

from vibesynergy.query import coach_replies
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.runtime import Runtime


class RunnerChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    monthly_cap_usd: float | None = None
    monthly_cap_on: bool | None = None  # off: no monthly limit
    schedule: dict[str, dict[str, Any]] | None = None
    models: dict[str, str] | None = None
    # {"provider", "model", "reasoning"} per task (#421); bool: an event task's "on"
    tasks: dict[str, dict[str, str | bool]] | None = None
    # The choice of a group's main or helper model: {"chat.main": {"provider", ...}} (#1058)
    group_models: dict[str, dict[str, str]] | None = None
    # The model that takes over when a provider fails (#1062); {} switches it off
    fallback: dict[str, str] | None = None
    local_url: str | None = None
    compatible_url: str | None = None
    # {"limited": the tick box, "max_runs": updates per day, "collapse_minutes": the wait, #260}
    advice: dict[str, int | bool] | None = None
    contact: dict[str, Any] | None = None  # the contact window: {"on", "start", "end"}
    # {"on", "holder", "level", "messages_per_day"} (#844)
    full_ai: dict[str, Any] | None = None
    caching: dict[str, bool | str] | None = None  # {"keep_warm", "ttl", "local_hints"}, #260


class ModelList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    force: bool = False  # the refresh button; otherwise only when the kept list is old


class TestRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: str


class ApiKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    provider: str = "anthropic"


class KeyClear(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = "anthropic"


class SignInStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str


class ReplyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


class NewReply(ReplyBody):
    entry_id: int


def _bad(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


def _bad_signin(exc: Any) -> JSONResponse:
    """A sign-in step that failed: a plain sentence and the code the page translates."""
    return JSONResponse(status_code=400, content={"error": str(exc), "code": exc.code})


def _session_id(request: Request) -> str | None:
    """The signed-in portal session (set by the login gate), to bind a sign-in to it."""
    current = getattr(request.state, "auth_session", None)
    return getattr(current, "id", None)


def build_coach_runner_router(rt: Runtime) -> APIRouter:
    router = APIRouter()

    @router.get("/coach-runner")
    def runner_overview() -> dict[str, Any]:
        return {"data": runner_q.overview(rt)}

    @router.post("/coach-runner/settings")
    def runner_settings(body: RunnerChange) -> Any:
        try:
            return {"data": runner_q.save_settings(rt, body.model_dump(exclude_none=True))}
        except runner_q.SettingsError as exc:
            return _bad(str(exc))

    @router.post("/coach-runner/models")
    def runner_models(body: ModelList) -> Any:
        """A provider's model list (#295), fetched with its own key; never the key itself."""
        try:
            return {"data": runner_q.models(rt, body.provider, force=body.force)}
        except runner_q.SettingsError as exc:
            return _bad(str(exc))

    @router.post("/coach-runner/test")
    def runner_test(body: TestRun) -> Any:
        try:
            return {"data": runner_q.test_run(rt, body.job)}
        except runner_q.TestRunError as exc:
            return _bad(str(exc))

    @router.post("/coach-runner/resend")
    def runner_resend(body: TestRun) -> Any:
        try:
            return {"data": runner_q.resend(rt, body.job)}
        except runner_q.TestRunError as exc:
            return _bad(str(exc))

    @router.post("/coach-runner/key")
    def runner_key(body: ApiKey) -> Any:
        try:
            return {"data": runner_q.set_key(rt, body.value, body.provider)}
        except runner_q.SettingsError as exc:
            return _bad(str(exc))

    @router.post("/coach-runner/key/clear")
    def runner_key_clear(body: KeyClear | None = None) -> dict[str, Any]:
        return {"data": runner_q.clear_key(rt, (body or KeyClear()).provider)}

    @router.post("/coach-runner/signin/start")
    def signin_start(body: SignInStart, request: Request) -> Any:
        try:
            return {
                "data": runner_q.signin_start(rt, body.provider, session_id=_session_id(request))
            }
        except runner_q.SignInError as exc:
            return _bad_signin(exc)

    @router.post("/coach-runner/signin/poll")
    def signin_poll(body: SignInStart, request: Request) -> Any:
        """One check on a device sign-in that is waiting for the code to be typed (#399)."""
        from vibesynergy.coach_runner import signin

        try:
            data = runner_q.signin_poll(rt, body.provider, session_id=_session_id(request))
            if data["state"] != "waiting":  # not one line every few seconds
                signin.log_outcome(data["state"])
            return {"data": data}
        except runner_q.SignInError as exc:
            signin.log_outcome(exc.code)
            return _bad_signin(exc)

    @router.post("/coach-runner/signin/unlink")
    def signin_unlink(body: SignInStart) -> Any:
        try:
            return {"data": runner_q.signin_unlink(rt, body.provider)}
        except runner_q.SignInError as exc:
            return _bad(str(exc))

    @router.get("/advice")
    def current_advice(date: str | None = None, lang: str = "en") -> Any:
        """The day's current advice (#89): the same as the dashboard, the coach page,
        vibesynergy_today and the mail. Default today."""
        from datetime import date as _date

        from vibesynergy.i18n import translator
        from vibesynergy.query import daily_advice

        try:
            day = _date.fromisoformat(date) if date else None
        except ValueError:
            return _bad("Not a date.")
        try:
            return {"data": daily_advice.current(rt, day, tr=translator(lang))}
        except RuntimeError:
            return _bad("The advice could not be computed.", 503)

    @router.post("/advice/refresh")
    def advice_refresh() -> Any:
        """Sync every source, then one AI advice run (the dashboard's Update advice)."""
        from vibesynergy.query import daily_advice

        try:
            return {"data": daily_advice.refresh(rt)}
        except runner_q.TestRunError as exc:
            return _bad(str(exc))

    @router.get("/advice/refresh")
    def advice_refresh_status(key: str, jobs: str = "") -> Any:
        from vibesynergy.query import daily_advice

        try:
            ids = [int(i) for i in jobs.split(",") if i.strip()]
            return {"data": daily_advice.refresh_status(rt, key, ids)}
        except ValueError:
            return _bad("Unknown refresh.")

    @router.get("/coach/continuity")
    def coach_continuity(lang: str | None = None) -> Any:
        """The continuity check (#115): gaps between the AI coach's thread and what was sent."""
        from vibesynergy import i18n
        from vibesynergy.query import coach_consistency

        tr = i18n.translator(lang) if lang else i18n.for_settings(rt.settings)
        return {"data": {"findings": coach_consistency.for_page(rt, tr)}}

    @router.get("/coach/report/{entry_id}")
    def coach_report(entry_id: int, lang: str | None = None) -> Any:
        from vibesynergy import i18n

        tr = i18n.translator(lang) if lang else i18n.for_settings(rt.settings)
        try:
            return {"data": runner_q.report(rt, entry_id, tr)}
        except LookupError:
            return _bad("This report no longer exists.", 404)

    @router.post("/coach/replies")
    def add_reply(body: NewReply) -> Any:
        from vibesynergy.coach_runner import reply_answer

        try:
            reply = coach_replies.add(rt.engine, body.entry_id, body.text)
        except LookupError:
            return _bad("This report no longer exists.", 404)
        except coach_replies.ReplyError as exc:
            return _bad(str(exc))
        # The AI coach's own short answer (#606): queued now, the tick is the safety net.
        reply["answering"] = reply_answer.queue(rt, reply) is not None
        return {"data": reply}

    @router.get("/coach/replies/{entry_id}")
    def entry_replies(entry_id: int) -> Any:
        """The thread under one report, for the page waiting for the AI coach's answer."""
        return {"data": coach_replies.for_entries(rt.engine, [entry_id])[entry_id]}

    @router.post("/coach/replies/{reply_id}")
    def edit_reply(reply_id: int, body: ReplyBody) -> Any:
        try:
            return {"data": coach_replies.edit(rt.engine, reply_id, body.text)}
        except LookupError:
            return _bad("This reply no longer exists.", 404)
        except coach_replies.ReplyError as exc:
            return _bad(str(exc))

    return router


def build_signin_callback_router(rt: Runtime) -> APIRouter:
    """``/auth/callback``: where a provider sends the browser back after signing in (#399).
    It sits under the login gate's open ``/auth/`` prefix, so it checks the portal session
    itself: the pending sign-in must belong to the session that started it. The outcome goes
    back to the page as ``?signin=`` (ok or an error code); codes and tokens never do."""
    from vibesynergy.coach_runner import signin
    from vibesynergy.portal.auth_gate import auth_required, cookie_value
    from vibesynergy.query import auth

    router = APIRouter()

    @router.get(signin.CALLBACK_PATH, include_in_schema=False)
    def callback(request: Request) -> RedirectResponse:
        params = {k: v for k, v in request.query_params.items() if isinstance(v, str)}
        session_id = None
        if auth_required(rt.settings):
            current = auth.session(rt.engine, cookie_value(request.scope))
            session_id = current.id if current is not None and current.mfa_ok else None
        try:
            if auth_required(rt.settings) and session_id is None:
                raise signin.OAuthError("state_invalid", "Log in first")
            signin.complete(rt, params, session_id=session_id)
            result = "ok"
        except signin.OAuthError as exc:
            result = exc.code
        signin.log_outcome(result)
        return RedirectResponse(f"{signin.PAGE}?signin={result}", status_code=303)

    return router
