"""Portal API routes: Training → Workouts (#443 phase 1), the workout library page. The
shipped workouts of the workout method and the athlete's own (private knowledge-base articles),
one workout with its steps, a copy of a workout into an own one, and (#443 phase 2) the edit
of an own one with a preview, and the workout of a planned session kept in the library."""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel

from vibesynergy.portal.api import PortalKit
from vibesynergy.query import knowledge, own_workouts, workout_method


class CopyRequest(BaseModel):
    id: str
    lang: str = "nl"


class StepsRequest(BaseModel):
    id: str
    sport: str
    steps: list[dict[str, Any]]


class SaveRequest(BaseModel):
    id: str
    lang: str = "nl"
    name: str
    purpose: str = ""
    sport: str
    steps: list[dict[str, Any]] | None = None
    version: int


class FromSessionRequest(BaseModel):
    session_id: str
    name: str | None = None
    lang: str = "nl"


def _lang(lang: str) -> str:
    return lang if lang in ("nl", "en") else "nl"


def register(kit: PortalKit) -> None:
    router = kit.router
    engine = kit.engine
    envelope = kit.envelope

    @router.get("/workouts")
    def workouts_list(lang: str = "nl") -> dict[str, Any]:
        """Every workout to pick from: shipped and own, with duration, and the sport profiles."""
        method = workout_method.load(engine)
        return envelope(own_workouts.library(engine, _lang(lang), method))

    @router.get("/workouts/one")
    def workouts_one(id: str, lang: str = "nl") -> Any:
        """One workout: its steps and repeat blocks, exercises and the sport's profile."""
        try:
            found = own_workouts.detail(engine, id, _lang(lang), workout_method.load(engine))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        return envelope(found)

    @router.post("/workouts/copy")
    def workouts_copy(request: CopyRequest) -> Any:
        """Copy a workout into an own one (a private article, logged with an undo)."""
        try:
            done = own_workouts.copy(
                engine,
                request.id,
                _lang(request.lang),
                workout_method.load(engine),
                author="user",
            )
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except knowledge.KnowledgeError as exc:
            return JSONResponse(status_code=409, content={"error": exc.code})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(done)

    @router.post("/workouts/preview")
    def workouts_preview(request: StepsRequest) -> Any:
        """The structure an edit of an own workout would give, nothing written."""
        try:
            found = own_workouts.preview(
                engine, request.id, request.sport, request.steps, workout_method.load(engine)
            )
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(found)

    @router.post("/workouts/save")
    def workouts_save(request: SaveRequest) -> Any:
        """Save an edit of an own workout: applied at once, logged with an undo."""
        try:
            done = own_workouts.save(
                engine,
                request.id,
                _lang(request.lang),
                workout_method.load(engine),
                name=request.name,
                purpose=request.purpose,
                sport=request.sport,
                steps=request.steps,
                expected_version=request.version,
                author="user",
            )
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except knowledge.KnowledgeError as exc:
            return JSONResponse(status_code=409, content={"error": exc.code})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(done)

    @router.post("/workouts/from-session")
    def workouts_from_session(request: FromSessionRequest) -> Any:
        """Keep the workout of a planned session in the library as an own workout."""
        try:
            done = own_workouts.from_session(
                engine,
                request.session_id,
                _lang(request.lang),
                workout_method.load(engine),
                author="user",
                name=request.name,
            )
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except knowledge.KnowledgeError as exc:
            return JSONResponse(status_code=409, content={"error": exc.code})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(done)
