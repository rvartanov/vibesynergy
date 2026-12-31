"""The answers the plan wizard starts with (``vibesynergy.query.start_answers``). For the
owner only: the router is not part of the portal behind a share link. While plan templates
are switched off the address does not exist."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from vibesynergy.core.timeutil import today_in
from vibesynergy.query import start_answers, template_season
from vibesynergy.runtime import Runtime


def build_start_answers_router(rt: Runtime) -> APIRouter:
    router = APIRouter()

    @router.get("/plan/start-answers")
    def answers(sport: str | None = None) -> dict[str, Any]:
        """Per sport of the goal each question with its value and where that comes from.
        ``sport``: the sport of the goal; without it, that of the builder's settings."""
        if not template_season.enabled():
            raise HTTPException(404)
        today = today_in(rt.settings.timezone)
        return {"data": start_answers.answers(rt.engine, rt.settings.data_dir, today, sport)}

    return router
