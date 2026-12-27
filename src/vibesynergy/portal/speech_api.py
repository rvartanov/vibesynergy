"""The portal's API for the speech service (#1047, ``coach_runner.speech``).

``GET /speech`` says whether there is a key and which voices there are; ``POST /speech/key`` and
``/speech/key/clear`` keep and remove the key (write-only, never given back). ``POST
/speech/listen`` takes one recording as its body and gives its words, ``POST /speech/captions``
answers the browser's offer for a connection that gives the words during the talking, ``GET
/speech/models`` lists the models to choose from and ``POST /speech/read`` gives a piece of text
as an MP3. ``POST /speech/live`` starts a live conversation (``speech_live``), ``/live/used``
keeps how long it lasts and ``/live/cap`` its monthly maximum. Never part of a share link.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from vibesynergy.coach_runner import speech, speech_live
from vibesynergy.query import chat as chat_q
from vibesynergy.runtime import Runtime


class Key(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


class Read(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    voice: str = ""
    language: str = ""
    model: str = ""


class Offer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sdp: str
    language: str = ""
    model: str = ""


class LiveOffer(Offer):
    voice: str = ""
    session_id: int | None = None


class LiveUsed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=200)
    seconds: int = Field(ge=0, le=86_400)
    hang_up: bool = False
    over: bool = False
    stop_in: int | None = Field(default=None, ge=0, le=86_400)


class LiveCap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool
    usd: float | None = None


def _error(exc: speech.SpeechError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"error": str(exc), "code": exc.code})


def build_speech_router(rt: Runtime) -> APIRouter:
    router = APIRouter()
    speech_live.resume(rt)

    @router.get("/speech")
    def speech_state() -> dict[str, Any]:
        return {"data": {**speech.state(rt), "live": speech_live.state(rt)}}

    @router.post("/speech/key")
    def speech_key(body: Key) -> Any:
        try:
            return {"data": {**speech.set_key(rt, body.value), "live": speech_live.state(rt)}}
        except speech.SpeechError as exc:
            return _error(exc)

    @router.post("/speech/key/clear")
    def speech_key_clear() -> dict[str, Any]:
        return {"data": {**speech.clear_key(rt), "live": speech_live.state(rt)}}

    @router.get("/speech/models")
    def speech_models() -> Any:
        try:
            return {"data": speech.models(rt)}
        except speech.SpeechError as exc:
            return _error(exc)

    @router.post("/speech/captions")
    def speech_captions(body: Offer) -> Any:
        try:
            return {"data": {"sdp": speech.captions(rt, body.sdp, body.language, body.model)}}
        except speech.SpeechError as exc:
            return _error(exc)

    @router.post("/speech/live")
    def speech_live_start(body: LiveOffer) -> Any:
        try:
            return {
                "data": speech_live.start(
                    rt,
                    body.sdp,
                    language=body.language,
                    model=body.model,
                    voice=body.voice,
                    session_id=body.session_id,
                )
            }
        except speech.SpeechError as exc:
            return _error(exc)
        except chat_q.ChatError as exc:
            return JSONResponse(status_code=404, content={"error": str(exc), "code": exc.code})

    @router.post("/speech/live/used")
    def speech_live_used(body: LiveUsed) -> dict[str, Any]:
        return {
            "data": speech_live.used(
                rt,
                body.id,
                body.seconds,
                hang_up=body.hang_up,
                over=body.over,
                stop_in=body.stop_in,
            )
        }

    @router.post("/speech/live/cap")
    def speech_live_cap(body: LiveCap) -> Any:
        try:
            return {"data": speech_live.set_cap(rt, body.on, body.usd)}
        except speech.SpeechError as exc:
            return _error(exc)

    @router.post("/speech/listen")
    async def speech_listen(request: Request, language: str = "", model: str = "") -> Any:
        audio = bytearray()
        async for chunk in request.stream():
            audio.extend(chunk)
            if len(audio) > speech.MAX_AUDIO:
                return _error(speech.SpeechError("This recording is too long.", "too_large", 413))
        kind = request.headers.get("content-type", "")
        try:
            text = await run_in_threadpool(speech.listen, rt, bytes(audio), kind, language, model)
        except speech.SpeechError as exc:
            return _error(exc)
        return {"data": {"text": text}}

    @router.post("/speech/read")
    def speech_read(body: Read) -> Response:
        try:
            sound = speech.read(rt, body.text, body.voice, body.language, body.model)
        except speech.SpeechError as exc:
            return _error(exc)
        return Response(sound, media_type="audio/mpeg", headers={"cache-control": "no-store"})

    return router
