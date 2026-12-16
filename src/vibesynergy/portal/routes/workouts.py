"""Portal API routes: Training → Workouts (#443 phase 1), the workout library page. The
shipped workouts of the workout method and the athlete's own (private knowledge-base articles),
one workout with its steps, and a copy of a workout into an own one."""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel

from vibesynergy.portal.api import PortalKit
from vibesynergy.query import knowledge, own_workouts, workout_method


class CopyRequest(BaseModel):
    id: str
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
