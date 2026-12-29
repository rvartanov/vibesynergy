"""Portal API routes: coach (split from portal/api.py). Order matters: api.py
registers these modules in sequence, so routes match exactly as before."""

from __future__ import annotations

import logging
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from vibesynergy.core.timeutil import Window
from vibesynergy.portal.api import (
    COMPARES,
    MAX_EXPLORER_METRICS,
    CoachLogRevert,
    CoachRetract,
    KnowledgeArticleEdit,
    KnowledgeDecision,
    KnowledgeRuleEdit,
    PortalKit,
    PublicationRequest,
    StrengthBaselineRequest,
    StrengthConfirmRequest,
)
from vibesynergy.query import (
    analysis,
    annotations,
    catalog,
    coach_workouts,
    knowledge,
    periods,
    publication,
)
from vibesynergy.query import series as qs

log = logging.getLogger(__name__)


def _shared(http: Request | None) -> bool:
    """Whether this request came through a share link; the chat calls without a request."""
    return http is not None and bool(http.scope.get("vibesynergy_share"))


def register(kit: PortalKit) -> None:
    router = kit.router
    rt = kit.rt
    engine = kit.engine
    today = kit.today
    envelope = kit.envelope
    shown = kit.shown

    @router.get("/coach/profiles")
    def coach_profiles_route(lang: str = "") -> dict[str, Any]:
        """The ready-made AI coach profiles in ``lang``, the chosen one and the own versions."""
        from vibesynergy.coach_runner import report
        from vibesynergy.query import coach_profiles

        return envelope(coach_profiles.listing(engine, lang or report.language(rt.settings)))

    @router.post("/coach/policy")
    def coach_policy_set(changes: dict[str, Any]) -> Any:
        """Choose the profile, humour, strictness or detail; the rest of the policy stays."""
        from vibesynergy.query import coach_profiles

        try:
            return envelope(coach_profiles.choose(engine, changes))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "profile_not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/coach/setup")
    def coach_setup_propose(request: dict[str, Any]) -> dict[str, Any]:
        """The AI coach's proposal for the coach's setup from one sentence (#463): a diff of
        profile, humour, strictness, detail, language and task switches with the change in
        cost. Nothing is changed; the answer says why when there is none (``off``, ``budget``
        or ``failed``)."""
        from vibesynergy.coach_runner import coach_setup

        return envelope(coach_setup.propose(rt, request.get("text")))

    @router.post("/coach/setup/apply")
    def coach_setup_apply(request: dict[str, Any]) -> Any:
        """Apply the lines of a proposal the athlete accepted, or undo some of them (the same
        lines with their old values). Money, keys and safety are refused."""
        from vibesynergy.query import coach_setup

        try:
            return envelope(
                coach_setup.apply(rt, request.get("lines") or [], undo=bool(request.get("undo")))
            )
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "profile_not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.put("/coach/profile/custom")
    def coach_profile_custom(request: dict[str, Any]) -> Any:
        """Save the athlete's own text of a profile; an empty text resets it."""
        from vibesynergy.query import coach_profiles

        slug = str(request.get("profile") or "")
        try:
            if request.get("reset"):
                return envelope(coach_profiles.reset_custom(engine, slug))
            return envelope(coach_profiles.save_custom(engine, slug, request.get("text") or ""))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "profile_not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/coach/tasks")
    def coach_tasks_route(http: Request) -> dict[str, Any]:
        from vibesynergy.query import coach_tasks, shared_view

        rows = coach_tasks.status_for(rt)
        return envelope({"tasks": shared_view.tasks(rows) if _shared(http) else rows})

    @router.get("/coach/report/{entry_id}")
    def coach_report(http: Request, entry_id: int, lang: str | None = None) -> Any:
        """One message with its replies: where a notice and the mail link to."""
        from vibesynergy import i18n
        from vibesynergy.query import change_entry, coach_runner

        tr = i18n.translator(lang) if lang else i18n.for_settings(rt.settings)
        try:
            found = coach_runner.report(rt, entry_id, tr, shared=_shared(http))
            if _shared(http):  # with the change it is about, as on the messages page
                change_entry.attach(engine, [found["entry"]])
            return {"data": shown(http, found, one=True)}
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "This report no longer exists."})

    @router.post("/coach/threshold-confirm/{entry_id}")
    def coach_threshold_confirm(entry_id: int) -> dict[str, Any]:
        try:
            return envelope(coach_workouts.confirm_threshold_change(engine, entry_id))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "proposal_not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/coach/retract/{entry_id}")
    def coach_retract_route(entry_id: int, request: CoachRetract) -> Any:
        """The athlete retracts any coach feed entry, with a reason (#80): a new row."""
        from vibesynergy.query import coach_retract

        try:
            return envelope(coach_retract.retract(engine, entry_id, request.reason, author="user"))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "entry_not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/coach/retract/{entry_id}/undo")
    def coach_retract_undo(entry_id: int) -> Any:
        """Undo a retraction (another appended row)."""
        from vibesynergy.query import coach_retract

        try:
            return envelope(coach_retract.restore(engine, entry_id, author="user"))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "entry_not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/activity-annotation-preview")
    def activity_annotation_preview(id: str, lang: str = "en") -> dict[str, Any]:
        """Additional public-safe block only; no provider calls or publication authority."""
        return envelope(annotations.preview(rt, id, language=lang))

    @router.get("/activity-publication-preview")
    def activity_publication_preview(
        id: str,
        destination: Literal["strava", "garmin"],
        lang: str = "en",
        along: bool = False,
        gear: bool = False,
    ) -> dict[str, Any]:
        """``along``: with his own name and text that the text sync sends in the same go.
        ``gear``: with the gear too, for the activity page. There a place that cannot be read
        now does not hold up the preview (``{"unknown": true}``)."""
        data = publication.preview(rt, id, destination, language=lang)
        if along:
            from vibesynergy.query import text_sync

            try:
                data = {**data, "along": text_sync.going_along(rt, id, gear=gear)}
            except Exception:
                if not gear:
                    raise
                log.warning("what goes along with a publication could not be read", exc_info=True)
                data = {**data, "along": {"unknown": True}}
        return envelope(data)

    @router.post("/activity-publication")
    def activity_publication(request: PublicationRequest) -> dict[str, Any]:
        return envelope(
            publication.publish(
                rt,
                request.id,
                request.destination,
                request.preview_version,
                language=request.language,
            )
        )

    @router.post("/activity-publication/remove")
    def activity_publication_remove(request: PublicationRequest) -> dict[str, Any]:
        return envelope(
            publication.unpublish(
                rt,
                request.id,
                request.destination,
                request.preview_version,
                language=request.language,
            )
        )

    @router.get("/daily-coaching")
    def daily_coaching(date: str | None = None, days_only: bool = False) -> dict[str, Any]:
        """Morning, evening, weekly and block reviews with freshness. Never creates work.
        ``days_only``: without week and block, for the Today page."""
        from datetime import date as _date

        from vibesynergy.query import daily_coach

        day = _date.fromisoformat(date) if date else None
        return envelope(daily_coach.read(rt, day, days_only=days_only))

    @router.get("/knowledge")
    def knowledge_index(http: Request) -> dict[str, Any]:
        """Articles and changes waiting for a decision."""
        return envelope(shown(http, knowledge.portal_index(engine)))

    @router.get("/knowledge/article")
    def knowledge_article(http: Request, slug: str) -> dict[str, Any]:
        try:
            return envelope(shown(http, knowledge.get_article(engine, slug), one=True))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    def _knowledge_decision(http: Request, proposal_id: str, decide) -> dict[str, Any]:
        try:
            if _shared(http):  # a link decides on what it shows
                waiting = shown(http, knowledge.pending_proposals(engine))
                if proposal_id not in {row["id"] for row in waiting}:
                    raise LookupError("no such proposal")
            return envelope(decide(engine, proposal_id, actor="user"))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except knowledge.KnowledgeError as exc:
            return JSONResponse(status_code=409, content={"error": exc.code})

    @router.post("/knowledge/proposal/approve")
    def knowledge_approve(request: KnowledgeDecision, http: Request = None) -> dict[str, Any]:  # pyright: ignore[reportArgumentType]
        return _knowledge_decision(http, request.id, knowledge.approve_proposal)

    @router.post("/knowledge/proposal/reject")
    def knowledge_reject(request: KnowledgeDecision, http: Request = None) -> dict[str, Any]:  # pyright: ignore[reportArgumentType]
        return _knowledge_decision(http, request.id, knowledge.reject_proposal)

    def _knowledge_write(write) -> Any:
        try:
            return envelope(write())
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except knowledge.KnowledgeError as exc:
            return JSONResponse(status_code=409, content={"error": exc.code})

    @router.get("/exercises/library")
    def exercise_library_route(lang: str = "en") -> dict[str, Any]:
        """The exercise library (#300) in the athlete's language, with the pictures of the
        active picture set: what a workout's exercise row opens to (workout_text.js)."""
        from vibesynergy.query import exercise_library

        return envelope(exercise_library.portal(engine, lang, rt.settings.data_dir))

    @router.get("/strength/baselines")
    def strength_baselines_route(lang: str = "en") -> dict[str, Any]:
        """Starting weights (#448, #457): per loaded exercise in the coming sessions or done
        lately, the weight it starts from now with its source, its max and whether it still
        waits for the athlete; waiting rows first."""
        from vibesynergy.query import strength_load

        return envelope(strength_load.baselines(engine, lang, today()))

    @router.post("/strength/baselines")
    def strength_baseline_save(request: StrengthBaselineRequest, lang: str = "en") -> Any:
        """Store a working weight (author ``portal``) and answer with the list again."""
        from vibesynergy.query import strength_load

        try:
            strength_load.set_baseline(
                engine,
                request.exercise,
                weight_kg=request.weight_kg,
                reps=request.reps,
                rpe=request.rpe,
                rir=request.rir,
                lifted_on=request.lifted_on or today(),
                basis=request.basis,
                note=request.note,
                author="portal",
                today=today(),
            )
        except strength_load.LoadError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(strength_load.baselines(engine, lang, today()))

    @router.post("/strength/baselines/confirm")
    def strength_baseline_confirm(request: StrengthConfirmRequest, lang: str = "en") -> Any:
        """One tap on "looks right": the weight the row shows becomes the athlete's own entry."""
        from vibesynergy.query import strength_load

        try:
            strength_load.confirm(engine, request.exercise, author="portal", today=today())
        except strength_load.LoadError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(strength_load.baselines(engine, lang, today()))

    @router.get("/exercises/picture-sets")
    def exercise_picture_sets() -> dict[str, Any]:
        """The installed picture sets and the active one (Settings → System)."""
        from vibesynergy.query import exercise_pictures

        return envelope(exercise_pictures.state(rt.settings.data_dir))

    @router.get("/exercises/pictures/{set_id}/{name}")
    def exercise_picture(set_id: str, name: str) -> Response:
        """One picture of an installed set, from this server only; a file its manifest does
        not list is not served."""
        from vibesynergy.query import exercise_pictures

        found = exercise_pictures.file_path(set_id, name)
        if found is None:
            return Response(status_code=404)
        return FileResponse(
            found[0], media_type=found[1], headers={"cache-control": "public, max-age=86400"}
        )

    @router.get("/knowledge/methods")
    def knowledge_methods(http: Request) -> dict[str, Any]:
        """Coach → Methods & rules: routine prompts, working method and evidence."""
        found = knowledge.methods_index(engine, markers=knowledge.private_markers(rt.settings))
        return envelope(shown(http, found))

    @router.get("/knowledge/archive")
    def knowledge_archive() -> dict[str, Any]:
        """Articles out of use. They stay in the change log and can be brought back."""
        return envelope({"articles": knowledge.archived_articles(engine)})

    @router.post("/knowledge/article/edit")
    def knowledge_article_edit(request: KnowledgeArticleEdit) -> Any:
        """Your own edit: saved at once as a new version (the change log keeps the old one)."""
        return _knowledge_write(
            lambda: knowledge.edit_article(
                engine,
                request.slug,
                author="user",
                expected_version=request.expected_version,
                title=request.title,
                body_md=request.body_md,
                status=request.status,
            )
        )

    @router.post("/knowledge/rule/edit")
    def knowledge_rule_edit(request: KnowledgeRuleEdit) -> Any:
        return _knowledge_write(
            lambda: knowledge.edit_rule(
                engine,
                request.id,
                author="user",
                expected_version=request.expected_version,
                text_value=request.text,
                active=request.active,
            )
        )

    @router.post("/knowledge/seed-prompts")
    def knowledge_seed_prompts() -> dict[str, Any]:
        """Copy docs/coach-prompts into the knowledge base; safe to repeat."""
        from vibesynergy.query import coach_prompts

        return envelope(
            {"prompts": coach_prompts.seed(engine, overlay=coach_prompts.overlay_dir(rt.settings))}
        )

    @router.get("/coach-log")
    def coach_log_entries(
        http: Request,
        kind: str | None = None,
        target: str | None = None,
        before: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Every version of the knowledge, rules and coach memory, newest first."""
        from vibesynergy.query import coach_log

        return envelope(
            coach_log.entries(
                engine, kind=kind, target=target, before=before, limit=limit, shared=_shared(http)
            )
        )

    @router.get("/coach-log/diff")
    def coach_log_diff(http: Request, kind: str, target: str, version: int) -> Any:
        from vibesynergy.query import coach_log

        try:
            return envelope(coach_log.diff(engine, kind, target, version, shared=_shared(http)))
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})

    @router.post("/coach-log/revert")
    def coach_log_revert(request: CoachLogRevert) -> Any:
        """Bring an older version back as the newest one. History is kept."""
        from vibesynergy.query import coach_log

        actor = "portal" if request.kind in coach_log.MEMORY_KINDS else "user"
        return _knowledge_write(
            lambda: coach_log.revert(
                engine, request.kind, request.target, request.version, actor=actor
            )
        )

    @router.get("/catalog")
    def catalog_page() -> dict[str, Any]:
        """Every metric with data (as the MCP tool vibesynergy_catalog), for the metric picker."""
        entries = catalog.catalogue(engine, coverage=True)
        return envelope({"metrics": list(entries.values())})

    @router.get("/series")
    def series_page(
        metrics: Annotated[list[str], Query()],
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        granularity: str | None = None,
        compare: str | None = None,
    ) -> dict[str, Any]:
        """Metrics explorer: the same aggregation as the MCP tool vibesynergy_series, plus
        summary statistics and, optionally, a comparison period shifted onto this one."""
        if not 1 <= len(metrics) <= MAX_EXPLORER_METRICS:
            raise ValueError(f"choose 1 to {MAX_EXPLORER_METRICS} metrics")
        catalog.check_metrics(engine, metrics)
        span = periods.resolve(period, start, end, today=today(), default="last_90d")
        first = qs.first_date(engine, metrics)
        if first and span.start < first <= span.end:  # "all time" starts at the first value
            span = Window(first, span.end)
        data = qs.series(engine, metrics, span, granularity=granularity or None, max_points=400)
        result: dict[str, Any] = {"series": data, "stats": qs.stats(engine, metrics, span)}
        if compare:
            if compare not in COMPARES:
                raise ValueError(f"compare must be one of {', '.join(COMPARES)}")
            other = analysis.previous_window(span, compare)
            shift = span.start - other.start
            before = qs.series(
                engine, metrics, other, granularity=data["granularity"], max_points=10_000
            )
            # Each comparison value is placed on the bucket it lines up with in this period.
            for row in before["rows"]:
                row[0] = str(qs.bucket(date.fromisoformat(row[0]) + shift, data["granularity"]))
            result["compare"] = {
                "kind": compare,
                "period": {"start": str(other.start), "end": str(other.end)},
                "series": before,
                "stats": qs.stats(engine, metrics, other),
            }
        return envelope(
            result,
            period={"start": str(span.start), "end": str(span.end)},
            units={m: catalog.KNOWN[m].unit for m in metrics if m in catalog.KNOWN},
        )

    @router.get("/schedule/progress")
    def schedule_progress(week: str) -> dict[str, Any]:
        """The week view (#424 phase c): the week of ``week`` against the plan per sport,
        with where the plan expected you to be by now and whether that is on track."""
        from vibesynergy.query import week_progress

        return envelope(
            week_progress.week_progress(
                engine, date.fromisoformat(week), today(), raw=getattr(rt, "raw", None)
            )
        )

    @router.get("/schedule")
    def schedule_page(start: str, end: str) -> dict[str, Any]:
        """Training → Calendar: per day planned and done, per week against targets."""
        from vibesynergy.query import horizon, schedule

        day = today()
        end_day = horizon.window(rt.settings.data_dir, day)[1]
        return envelope(
            schedule.calendar(
                engine,
                date.fromisoformat(start),
                date.fromisoformat(end),
                day,
                end_day,
                rt.settings.data_dir,
            )
        )
