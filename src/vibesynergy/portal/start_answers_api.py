"""The answers the plan wizard starts with (``vibesynergy.query.start_answers``). For the
owner only: the router is not part of the portal behind a share link. While plan templates
are switched off the address does not exist."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query

from vibesynergy.core.timeutil import today_in
from vibesynergy.query import (
    plan_start,
    race_predictions,
    start_answers,
    template_season,
    threshold_tests,
)
from vibesynergy.query import thresholds as stored_thresholds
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

    @router.get("/plan/form")
    def form(lang: str = "en") -> dict[str, Any]:
        """The goals and methods of the plan form, with what a plan template lacks for each,
        and whether an AI coach can take the answers."""
        from vibesynergy.coach_runner import chat

        if not template_season.enabled():
            raise HTTPException(404)
        today = today_in(rt.settings.timezone)
        lang = "nl" if lang == "nl" else "en"
        found = plan_start.form(rt.engine, rt.settings.data_dir, today, lang)
        return {"data": {**found, "coach": chat.unavailable(rt)}}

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

    @router.get("/plan/threshold-from-test")
    def from_test(
        sport: Literal["ride", "swim"],
        watts: float | None = Query(None, gt=0, le=2000),
        long_s: float | None = Query(None, gt=0, le=7200),
        short_s: float | None = Query(None, gt=0, le=7200),
    ) -> dict[str, Any]:
        """The threshold the test of the knowledge base points to, worked out as from a
        recorded test: FTP from the mean power (``watts``), or CSS from the two swims. None when
        the result cannot be right."""
        if not template_season.enabled():
            raise HTTPException(404)
        proto, value = threshold_tests.protocol(rt.engine), None
        test = start_answers.test_of(proto, sport)
        if test and sport == "ride" and watts:
            value = threshold_tests.ftp_from(watts, proto)
        elif test and sport == "swim" and long_s and short_s:
            value = threshold_tests.css_from(long_s, short_s, proto)
        if value is not None:
            of, metric = ("bike", "ftp") if sport == "ride" else ("swim", "css")
            try:
                stored_thresholds.validate(of, metric, value)
            except ValueError:
                value = None
        return {"data": {"value": value}}

    return router
