"""The answers the plan wizard starts with (``vibesynergy.query.start_answers``). For the
owner only: the router is not part of the portal behind a share link. While plan templates
are switched off the address does not exist."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from vibesynergy.core.timeutil import today_in
from vibesynergy.query import race_predictions, start_answers, template_season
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

    @router.get("/plan/threshold-from-result")
    def from_result(
        metres: float = Query(ge=400, le=200_000), seconds: float = Query(ge=30, le=172_800)
    ) -> dict[str, Any]:
        """The threshold pace (s/km) a run of ``metres`` in ``seconds`` points to: an estimate,
        with the formula of the race predictions. None when the run is too short or too long."""
        if not template_season.enabled():
            raise HTTPException(404)
        hour = race_predictions.hour_metres(seconds, metres)
        pace = round(race_predictions.HOUR / hour * 1000, 1) if hour else None
        return {"data": {"pace_s_per_km": pace}}

    return router
