"""Portal API routes: core (split from portal/api.py). Order matters: api.py
registers these modules in sequence, so routes match exactly as before."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from fastapi import Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response

from vibesynergy import __version__
from vibesynergy.core import localisation
from vibesynergy.core.timeutil import Window
from vibesynergy.portal.api import (
    INTRADAY_METRICS,
    INTRADAY_MINUTES,
    TODAY_METRICS,
    TREND_DAYS,
    ActivityEffortRequest,
    ActivityInsightCorrection,
    ActivityPublishTick,
    ActivityPurposeRequest,
    ActivitySectionRestore,
    ActivityTextRestore,
    ActivityTextsRequest,
    AgreementChange,
    GearAvailableRequest,
    GearDefaultRequest,
    GearEdit,
    GearMapRequest,
    GearOwnRequest,
    GearServiceAdd,
    GearServiceDone,
    InboxSeen,
    PlanChangeRequest,
    PlanDraftRequest,
    PlanRevisionComment,
    PortalKit,
    WorkoutGearRequest,
    WorkoutMediaChange,
    WorkoutMediaEdit,
    WorkoutMediaUndo,
    _date,
    tile_url,
)
from vibesynergy.query import (
    activity_effort,
    body_sizes,
    catalog,
    chart_ranges,
    coach_workouts,
    key_sessions,
    periods,
    training,
    views,
    workouts,
)
from vibesynergy.query import plan as plan_q
from vibesynergy.query import series as qs


def register(kit: PortalKit) -> None:
    router = kit.router
    rt = kit.rt
    engine = kit.engine
    settings = kit.settings
    today = kit.today
    envelope = kit.envelope

    @router.get("/about")
    def about_version() -> dict[str, Any]:
        """The running version, commit, schema and last deploy. Read-only."""
        from vibesynergy.query import about

        return envelope(about.about(rt))

    @router.post("/about/check")
    def check_updates() -> dict[str, Any]:
        """Ask GitHub now whether a newer version is waiting (the Check for updates button)."""
        from vibesynergy.query import about

        return envelope(about.about(rt, fresh=True))

    @router.get("/meta")
    def meta(request: Request) -> dict[str, Any]:
        """What every page needs once: today's date, units, sources, the metric catalogue;
        behind a share link also what it shows (title, pages, whether it may write)."""
        from vibesynergy.coach_runner import chat
        from vibesynergy.coach_runner import settings as runner_settings
        from vibesynergy.query import workout_reading

        status = views.sync_status(engine)
        link = request.scope.get("vibesynergy_share")
        loc = localisation.for_settings(settings)
        signed_in = request.scope.get("state", {}).get("auth_session")
        athlete_key = None if link else (str(signed_in.account_id) if signed_in else "local")
        return envelope(
            {
                "version": __version__,
                "today": str(today()),
                "units": settings.units,
                "weather_units": {"temperature": loc.temperature, "wind": loc.wind},
                "localisation": localisation.for_portal(settings),
                "sources": sorted({d["source"] for d in status["datasets"]}),
                "problems": len(status["problems"]),
                "metrics": {m.id: m.to_dict() for m in catalog.KNOWN.values()},
                "tiles": tile_url(settings),
                "coach_chat": not link and chat.configured(runner_settings.load(rt)),
                "share": link.public() if link else None,
                # Whose browser drafts these are (#677): an opaque id, never shown.
                "athlete": athlete_key,
                # A workout in plain words; the athlete's own values never behind a share link.
                "workout_reading": workout_reading.reading(engine, shared=bool(link)),
            }
        )

    @router.get("/today")
    def today_page(request: Request, date: str | None = None) -> dict[str, Any]:
        """The day page's summary (fast; the timeline comes from /day): the day's numbers
        with baselines, 14-day trends and what was planned for the day."""
        when = _date(date) if date else today()
        span = Window(when - timedelta(days=TREND_DAYS - 1), when)
        day = views.day(engine, when)
        if request.scope.get("vibesynergy_share"):
            day = body_sizes.left_out(day)
        # The day already holds the baselines of its own five metrics: not computed twice.
        baselines: dict[str, Any] = {}
        for m in TODAY_METRICS:
            if m in views.DAY_BASELINE_METRICS:
                found = (day.get("vs_baseline_60d") or {}).get(m)
                found = dict(found) if found is not None else None
            else:
                found = qs.baseline(engine, m, when)
            if found is not None:
                baselines[m] = found
        trend = qs.series(engine, TODAY_METRICS, span, granularity="day", max_points=TREND_DAYS)
        calendar = plan_q.plan(
            engine,
            Window(when, when),
            today(),
            include_calendar=not request.scope.get("vibesynergy_share"),
            include_sync_status=False,
        )
        key_sessions.mark(engine, rt.settings.data_dir, calendar["items"])
        activity_effort.attach_full(
            engine,
            rt.raw,
            day["activities"],
            activity_effort.planned_by_group(calendar["items"]),
            suggest=True,
        )
        return envelope(
            {
                "date": str(when),
                "day": day,
                "baselines": baselines,
                "trend": trend,
                # Where a number crosses a limit, for the tiles' trend lines (#218).
                "ranges": chart_ranges.daily(engine, when),
                "units": {m: catalog.KNOWN[m].unit for m in TODAY_METRICS},
                "plan": calendar["items"],
                "plan_source": calendar["plan_source"],
            },
            period={"start": str(span.start), "end": str(span.end)},
        )

    @router.get("/day")
    def day_page(request: Request, date: str | None = None) -> dict[str, Any]:
        """The Day page: everything for one date, with a timeline in local minutes since
        midnight (0-1440) for the intraday samples, the night's sleep stages and activities."""
        when = _date(date) if date else today()
        tz = ZoneInfo(settings.timezone)
        midnight = datetime.combine(when, time(), tzinfo=tz)
        day = views.day(engine, when)
        if request.scope.get("vibesynergy_share"):
            day = body_sizes.left_out(day)
        nights = views.sleep(engine, Window(when, when), stages=True)["nights"]
        intraday = training.intraday(
            rt.parquet,
            when,
            settings.timezone,
            metrics=INTRADAY_METRICS,
            resample_min=INTRADAY_MINUTES,
        )

        def minute(iso: str | None) -> float | None:
            if not iso:
                return None
            moment = datetime.fromisoformat(iso)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            return round((moment - midnight).total_seconds() / 60, 1)

        stages = [
            {"start": minute(s["start_utc"]), "end": minute(s["end_utc"]), "stage": s["stage"]}
            for s in (nights[0].get("stages", []) if nights else [])
        ]
        activities = [
            {
                "id": (a["sources"] or [a["group_id"]])[0],
                "name": a["name"],
                "sport": a["sport"],
                "start": minute(a["start_utc"]),
                "end": round(
                    (minute(a["start_utc"]) or 0) + (a["elapsed_s"] or a["moving_s"] or 0) / 60, 1
                ),
            }
            for a in day["activities"]
            if a["start_utc"]
        ]
        return envelope(
            {
                "date": str(when),
                "day": day,
                "timeline": {
                    "minutes_per_sample": INTRADAY_MINUTES,
                    "columns": intraday["columns"],
                    "rows": intraday["rows"],
                    "sleep_stages": stages,
                    "activities": activities,
                },
                "units": {m: catalog.KNOWN[m].unit for m in catalog.KNOWN},
            },
            period={"start": str(when), "end": str(when)},
        )

    @router.get("/activities")
    def activities_page(
        request: Request,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        sport: str | None = None,
        text: str | None = None,
        sort: str = "date",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Activities list: the same search as the MCP tool vibesynergy_activities."""
        span = periods.resolve(period, start, end, today=today(), default="all")
        data = views.activities(
            engine,
            span,
            sport=sport or None,
            text=text or None,
            sort=sort,
            limit=max(1, min(limit, 200)),
            offset=max(0, offset),
        )
        data["sports"] = views.sports(engine)
        activity_effort.attach_compact(engine, rt.raw, data["activities"])
        # The list is a feed of cards (key figures, a map, photos): a few photos per card.
        from vibesynergy.query import activity_feed

        media = activity_feed.photos_for(
            engine,
            [a["group_id"] for a in data["activities"]],
            shared=bool(request.scope.get("vibesynergy_share")),
        )
        for row in data["activities"]:
            if row["group_id"] in media:
                row["media"] = media[row["group_id"]]
        return envelope(data, period={"start": str(span.start), "end": str(span.end)})

    @router.get("/activity-route")
    def activity_route(id: str, points: int = 200) -> Any:
        """A light route for a card in the activities list: at most ``points`` positions."""
        from vibesynergy.query import activity_feed

        try:
            group = views.resolve_activity(engine, id)
        except (KeyError, ValueError) as exc:
            return JSONResponse(status_code=404, content={"error": str(exc)})
        line = activity_feed.route(engine, rt.parquet, group, points=max(20, min(points, 500)))
        reply = JSONResponse(envelope({"id": group, "route": line}))
        # A route does not change; the browser may keep it for a day.
        reply.headers["Cache-Control"] = "private, max-age=86400"
        return reply

    @router.get("/activity")
    def activity_page(id: str, max_points: int = 1500) -> Any:
        """One activity: the merged summary, each source's copy, laps, zones, and its
        streams (averaged into at most max_points samples) for the map and charts."""
        try:
            detail = views.activity_detail(engine, rt.parquet, id)
        except views.NoActivity:
            return JSONResponse(
                status_code=404,
                content={
                    "error": "This activity is not here, or not any more.",
                    "code": "no_activity",
                },
            )
        streams = None
        if detail["streams"]:
            streams = views.activity_streams(
                engine, rt.parquet, id, max_points=max(50, min(max_points, 5000))
            )
        detail["effort"] = _effort_with_suggestion(detail["activity"], id)
        try:
            detail["gear"] = workouts.activity_gear_of(engine, rt.raw, id, today())
        except Exception:  # the gear picker must never break the activity page
            detail["gear"] = None
        try:
            detail["own_load"] = training.load_of_activity(rt, id)
        except Exception:  # the load line must never break the activity page
            detail["own_load"] = None
        detail["multisport"] = _multisport_of(detail["activity"])
        return envelope({**detail, "stream_data": streams})

    def _effort_with_suggestion(act: dict[str, Any], id: str) -> dict[str, Any]:
        """RPE and Feel of the activity, with a suggestion where nothing is filled in; the
        suggestion looks at the plan item the session completed."""
        planned = None
        try:
            day = date.fromisoformat(str(act["local_date"])[:10])
            items = plan_q.plan(
                engine, Window(day, day), today(), include_calendar=False, include_sync_status=False
            )["items"]
            planned = activity_effort.planned_by_group(items)
        except Exception:  # the suggestion then goes without the plan
            planned = None
        return activity_effort.for_activity(engine, rt.raw, id, planned, suggest=True)

    def _multisport_of(act: dict[str, Any]) -> dict[str, Any] | None:
        """The holder's parts, or the holder a part belongs to."""
        day = date.fromisoformat(str(act["local_date"])[:10])
        rows = views.activities(engine, Window(day, day), limit=50)["activities"]
        me = next((r for r in rows if r["group_id"] == act["group_id"]), None)
        if me is None:
            return None
        by_id = {r["group_id"]: r for r in rows}
        brief = ("group_id", "name", "sport", "moving_s", "distance_m")
        if me.get("parts"):
            parts = [by_id[i] for i in me["parts"] if i in by_id]
            return {"parts": [{k: p.get(k) for k in brief} for p in parts]}
        if me.get("part_of") in by_id:
            holder = by_id[me["part_of"]]
            return {"holder": {k: holder.get(k) for k in brief}}
        return None

    @router.post("/activity-effort")
    def activity_effort_save(request: ActivityEffortRequest) -> dict[str, Any]:
        """Save RPE (1-10) and/or Feel (1-5, 1 = Strong); your entry wins over Garmin's."""
        return envelope(
            activity_effort.set_effort(
                engine,
                rt.raw,
                request.id,
                rpe=request.rpe,
                feel=request.feel,
                fields=set(request.fields) if request.fields is not None else None,
            )
        )

    @router.get("/activity-texts")
    def activity_texts_route(id: str, lang: str = "en") -> dict[str, Any]:
        """The workout page's texts (#114): name, public and private part, their history and
        the Publish tick. Never behind a share link (not in share.PAGES)."""
        from vibesynergy.query import workout_page

        return envelope(workout_page.page(rt, id, language=_lang(lang)))

    @router.post("/activity-texts")
    def activity_texts_save(request: ActivityTextsRequest, lang: str = "en") -> dict[str, Any]:
        from vibesynergy.query import workout_page

        return envelope(
            workout_page.save_texts(
                rt,
                request.id,
                name=request.name,
                public=request.public,
                private=request.private,
                language=_lang(lang),
            )
        )

    @router.post("/activity-texts/restore")
    def activity_texts_restore(request: ActivityTextRestore, lang: str = "en") -> dict[str, Any]:
        from vibesynergy.query import workout_page

        return envelope(
            workout_page.restore_text(rt, request.id, request.version, language=_lang(lang))
        )

    @router.post("/activity-insight-correction")
    def activity_insight_correction(
        request: ActivityInsightCorrection, lang: str = "en"
    ) -> dict[str, Any]:
        """Your comment on the AI-coach insight (#114): stored privately, and the insight is
        written again with it in mind. Never behind a share link."""
        from vibesynergy.query import workout_page

        try:
            done = workout_page.correct_insight(rt, request.id, request.text, language=_lang(lang))
        except workout_page.NoInsight as exc:
            return JSONResponse(status_code=409, content={"error": str(exc), "code": "no_insight"})
        return envelope(done)

    @router.post("/activity-publish")
    def activity_publish_tick(request: ActivityPublishTick):
        """The Publish tick: the guarded publish or unpublish of the VibeSynergy section."""
        from vibesynergy.query import publication, workout_page

        try:
            done = workout_page.set_published(rt, request.id, request.publish)
        except workout_page.NotPublishable as exc:
            return JSONResponse(status_code=409, content={"error": str(exc), "code": exc.code})
        except publication.Conflict as exc:
            # The section changed on the platform (#228): said on the page, not a crash.
            return JSONResponse(status_code=409, content={"error": str(exc), "code": "conflict"})
        return envelope(done)

    @router.post("/activity-publish/restore")
    def activity_section_restore(request: ActivitySectionRestore):
        """Put the VibeSynergy section back below the platform's current text (#228)."""
        from vibesynergy.query import workout_page

        try:
            done = workout_page.restore_section(rt, request.id, request.destination)
        except workout_page.NotPublishable as exc:
            return JSONResponse(status_code=409, content={"error": str(exc), "code": exc.code})
        return envelope(done)

    def _lang(value: str) -> str:
        return value if value in ("en", "nl") else "en"

    @router.post("/activity-purpose")
    def activity_purpose(request: ActivityPurposeRequest) -> dict[str, Any]:
        from vibesynergy.query import session_purpose, threshold_tests

        try:
            stats = session_purpose.set_override(
                engine, request.id, request.purpose, reason=request.reason
            )
            # A race or test computes its thresholds as proposals; another purpose withdraws
            # the open ones it gave (#84).
            calculated = threshold_tests.follow_purpose(engine, rt.parquet, request.id)
            return envelope({**stats, "thresholds": calculated})
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "activity_not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/inbox")
    def inbox_route() -> dict[str, Any]:
        """What waits on you: decisions first, then notices."""
        from vibesynergy.query import inbox

        return envelope(inbox.inbox(rt, today()))

    @router.post("/inbox/seen")
    def inbox_seen_route(request: InboxSeen):
        """One notice was read (``key``), or all up to ``until`` with those in ``keys``."""
        from vibesynergy.query import inbox

        try:
            if request.key:
                inbox.mark_read(settings.data_dir, request.key)
            else:
                inbox.mark_seen(settings.data_dir, request.until, request.keys)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(inbox.marks(settings.data_dir))

    @router.post("/plan_proposals/{proposal_id}/{decision}")
    def plan_proposal_decide(proposal_id: int, decision: str):
        """Approve (and carry out) or reject a plan change an AI coach proposed (#118)."""
        from vibesynergy.query import inbox, plan_proposals

        try:
            if decision == "approve":
                found = plan_proposals.approve(rt, proposal_id)
            elif decision == "reject":
                found = plan_proposals.reject(engine, proposal_id)
            else:
                return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope({"proposal": found, "inbox": inbox.inbox(rt, today())})

    @router.post("/plan_chat_changes/{change_id}/undo")
    def plan_chat_change_undo(change_id: int):
        """Undo a plan change an AI app applied because the athlete agreed in the chat
        (#319): its stored inverse, carried out as the athlete."""
        from vibesynergy.query import chat_approval, inbox

        try:
            found = chat_approval.undo(rt, change_id)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope({"change": found, "inbox": inbox.inbox(rt, today())})

    @router.get("/plan/revisions")
    def plan_revisions_route(limit: int = 10) -> dict[str, Any]:
        """The plan's latest revisions (#229): cause, reason, what the entry must say, the
        per-week before and after, and the comments. Newest first."""
        from vibesynergy.query import plan_revision

        return envelope({"revisions": plan_revision.latest(engine, limit)})

    @router.get("/plan/season")
    def plan_season_route(
        revisions: int = 3,
        revision: int | None = None,
        year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
    ) -> dict[str, Any]:
        """The season overview (#229 phase 4): every week up to the A race or the last race
        (phase, kind, hours per sport, races and events, this week marked, the weeks beyond
        the horizon marked), and the latest revisions with their per-week diff. With
        ``year`` the weeks of that calendar year (Calendar → Overview, #247)."""
        from vibesynergy.query import horizon, season_view

        day = today()
        end = horizon.window(rt.settings.data_dir, day)[1]
        return envelope(
            season_view.overview(
                engine,
                day,
                end,
                revisions=min(max(revisions, 1), 10),
                include=revision,
                data_dir=rt.settings.data_dir,
                year=year,
            )
        )

    # The athlete's own changes to the builder settings and races (#245): a preview first,
    # then Doorvoeren (carried out at once, the replan queued without the quiet wait) or a
    # draft that changes nothing.

    def _change_error(exc: Exception) -> JSONResponse:
        from vibesynergy.query import plan_changes

        if isinstance(exc, LookupError):
            return JSONResponse(status_code=404, content={"error": "not_found"})
        if isinstance(exc, plan_changes.ChangeError) and exc.code:
            return JSONResponse(
                status_code=400,
                content={"error": str(exc), "code": exc.code, "values": exc.values},
            )
        return JSONResponse(status_code=400, content={"error": str(exc)})

    def _edits(request: PlanChangeRequest) -> list[dict[str, Any]]:
        from vibesynergy.query import plan_changes

        return [*plan_changes.edits_of(engine, request.drafts), *request.edits]

    @router.post("/plan/preview")
    def plan_preview_route(request: PlanChangeRequest):
        """What the edits (and drafts) would change in the season plan: a dry run of the
        season engine, nothing written. Also says whether the edit reshapes the plan at all
        (``reshapes``: a name or note change saves without a preview)."""
        from vibesynergy.query import plan_changes

        try:
            edits = _edits(request)
            checked = plan_changes.check_all(engine, edits)
            if not any(plan_changes.reshapes(engine, e) for e in checked):
                return envelope({"reshapes": False})
            found = plan_changes.preview_with_token(engine, rt.settings.data_dir, today(), edits)
        except (LookupError, ValueError) as exc:
            return _change_error(exc)
        return envelope({"reshapes": True, **found})

    @router.post("/plan/changes")
    def plan_changes_route(request: PlanChangeRequest):
        """Doorvoeren: save the edits (and drafts, which are then gone), rebuild the season
        from the first affected week at once (one revision with its notice) and queue the
        AI coach's fine-tuning without the quiet wait."""
        from vibesynergy.query import plan_changes

        try:
            edits = _edits(request)
            done = plan_changes.commit(
                rt,
                edits,
                author="portal",
                builder_author="athlete",
                today=today(),
                reason="changed in the portal",
                when=request.when,
                seen=request.token,
            )
        except plan_changes.RevisionRunning as exc:
            # Nothing saved: the athlete chooses wait, interrupt or draft (#267).
            return JSONResponse(
                status_code=409,
                content={"error": str(exc), "code": "revision_running", "values": exc.running},
            )
        except (LookupError, ValueError) as exc:
            return _change_error(exc)
        if done.get("changed"):
            # The plan moved since the preview: nothing was saved, the drafts stay, and the
            # athlete sees what would change now and confirms again.
            return envelope({**done, "drafts": plan_changes.drafts(engine)})
        plan_changes.discard(engine, request.drafts)
        return envelope({**done, "drafts": plan_changes.drafts(engine)})

    @router.get("/plan/revision-status")
    def plan_revision_status_route():
        """Where the running plan revision is (#267): the builder, the AI coach's
        fine-tuning or the mirror to intervals.icu and Garmin, or "Schema herzien" with its
        revision for a few minutes after; and how many changes wait for it."""
        from vibesynergy.coach_runner import replan

        return envelope({"progress": replan.progress(rt)})

    @router.get("/plan/panel")
    def plan_panel_route():
        """The internal review of the season plan: its last outcome, whether one runs, and
        why one cannot be started now."""
        from vibesynergy.coach_runner import plan_panel

        return envelope({"panel": plan_panel.state(rt, today())})

    @router.post("/plan/panel")
    def plan_panel_start():
        """Laat toetsen: queue a review of the plan as it is. Nothing in the plan changes."""
        from vibesynergy.coach_runner import plan_panel

        try:
            return envelope({"panel": plan_panel.request(rt)})
        except plan_panel.PanelError as exc:
            return JSONResponse(status_code=409, content={"error": str(exc)})

    @router.get("/plan/drafts")
    def plan_drafts_route():
        """The open drafts: builder settings and race or event edits that change nothing
        until they are carried out."""
        from vibesynergy.query import plan_changes

        return envelope({"drafts": plan_changes.drafts(engine)})

    @router.post("/plan/drafts")
    def plan_draft_save(request: PlanDraftRequest):
        """Opslaan als concept: one per subject (a new one replaces it)."""
        from vibesynergy.query import plan_changes

        try:
            found = plan_changes.save_draft(
                engine, request.edit, author="portal", draft_id=request.id
            )
        except (LookupError, ValueError) as exc:
            return _change_error(exc)
        return envelope({"draft": found, "drafts": plan_changes.drafts(engine)})

    @router.post("/plan/drafts/{draft_id}/delete")
    def plan_draft_delete(draft_id: int):
        """Weggooien: the draft is gone; nothing else changes."""
        from vibesynergy.query import plan_changes

        if not plan_changes.discard(engine, [draft_id]):
            return JSONResponse(status_code=404, content={"error": "not_found"})
        return envelope({"drafts": plan_changes.drafts(engine)})

    @router.get("/plan/revisions/{revision_id}")
    def plan_revision_route(revision_id: int):
        """One revision with every change's state before and after."""
        from vibesynergy.query import plan_revision

        try:
            return envelope({"revision": plan_revision.get(engine, revision_id)})
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})

    @router.post("/plan/revisions/{revision_id}/revert")
    def plan_revision_revert(revision_id: int):
        """ "Herstellen": the athlete undoes a whole revision, at once."""
        from vibesynergy.query import (
            equipment_plan,
            plan_changes,
            plan_model,
            plan_revision,
            standing_agreements,
        )

        try:
            done = plan_revision.revert(
                engine,
                revision_id,
                author="portal",
                today=today(),
                language=plan_changes.plan_language(rt.settings.data_dir),
            )
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        equipment_plan.restore(engine, rt.settings.data_dir, revision_id)
        standing_agreements.restore(engine, rt.settings.data_dir, revision_id)
        plan_model.mirror_soon(rt.jobs)
        return envelope(done)

    @router.post("/plan/revisions/{revision_id}/comments")
    def plan_revision_comment(revision_id: int, request: PlanRevisionComment):
        """ "Commentaar geven": the athlete's comment on a revision; the AI coach reads it."""
        from vibesynergy.query import plan_revision

        try:
            found = plan_revision.add_comment(engine, revision_id, request.text, author="user")
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope({"comment": found})

    @router.get("/changes")
    def changes_route(subject: str | None = None, limit: int = 10):
        """Changes applied without approval, plan revisions and KB changes in one shape
        (#236), newest first."""
        from vibesynergy.query import change_entry

        try:
            return envelope({"changes": change_entry.latest(engine, subject=subject, limit=limit)})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/changes/{subject}/{change_id}/revert")
    def change_revert(subject: str, change_id: int):
        """ "Herstellen" for any applied change (#236): a plan revision as a whole, or a KB
        change (the version before it comes back)."""
        from vibesynergy.query import (
            change_entry,
            equipment_plan,
            knowledge,
            plan_changes,
            plan_model,
            plan_revision,
            standing_agreements,
        )

        try:
            if subject == change_entry.PLAN_REVISION:
                done = plan_revision.revert(
                    engine,
                    change_id,
                    author="portal",
                    today=today(),
                    language=plan_changes.plan_language(rt.settings.data_dir),
                )
                equipment_plan.restore(engine, rt.settings.data_dir, change_id)
                standing_agreements.restore(engine, rt.settings.data_dir, change_id)
                plan_model.mirror_soon(rt.jobs)
            elif subject == change_entry.KB_CHANGE:
                done = knowledge.revert_change(engine, change_id, author="user")
            else:
                return JSONResponse(status_code=404, content={"error": "not_found"})
            return envelope({**done, "change": change_entry.get(engine, subject, change_id)})
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except knowledge.KnowledgeError as exc:
            return JSONResponse(status_code=409, content={"error": exc.code})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/changes/{subject}/{change_id}/comments")
    def change_comment_route(subject: str, change_id: int, request: PlanRevisionComment):
        """ "Commentaar geven" on any applied change (#236); the AI coach reads it."""
        from vibesynergy.query import change_entry

        if subject not in change_entry.SUBJECTS:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        try:
            found = change_entry.add_comment(
                engine, subject, change_id, request.text, author="user"
            )
        except LookupError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope({"comment": found, "change": change_entry.get(engine, subject, change_id)})

    @router.post("/plan_conflict/{mirror}/resume")
    def plan_conflict_resume(mirror: str):
        """The athlete confirms the other app is stopped (#110): the mirror puts the plan
        back again, now for intervals.icu, at its next run for Garmin."""
        from vibesynergy import alerts
        from vibesynergy.query import garmin_strength, inbox, plan_conflict, plan_model

        try:
            done = plan_conflict.resume(engine, mirror, by="athlete")
        except ValueError:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        # The alert ends by his own doing: no "resolved" message for it (#224).
        alerts.note_athlete_resolved(settings, kind="plan_conflict", key=f"plan_conflict:{mirror}")
        if mirror == plan_conflict.INTERVALS:
            plan_model.mirror_soon(rt.jobs)
        elif mirror == plan_conflict.GARMIN:
            rt.jobs.enqueue(garmin_strength.JOB, {}, dedupe_key=garmin_strength.JOB, priority=5)
        return envelope({**done, "inbox": inbox.inbox(rt, today())})

    @router.post("/garmin/deliver_now")
    def garmin_deliver_now():
        """ "Try again" on the horizon card (#232): copy the plan to intervals.icu and deliver
        to Garmin now instead of at the next run. Both jobs are queued, once. ``sessions``
        says per session of the horizon what that does (#445): unchanged, sending, or not
        sent and why."""
        from vibesynergy.portal import prefs
        from vibesynergy.query import garmin_strength, plan_model

        mirror = plan_model.mirror_soon(rt.jobs)
        garmin = rt.jobs.enqueue(
            garmin_strength.JOB, {}, dedupe_key=garmin_strength.JOB, priority=5
        )
        stored = prefs.load(settings.data_dir)
        try:
            sessions = garmin_strength.send_report(
                engine,
                today(),
                tuple(stored.get("garmin_delivery") or ()),
                prefs.horizon_days(settings.data_dir) - 1,
                garmin_strength.marks_from(stored),
                garmin_strength.pool_of(settings.data_dir),
            )
        except Exception:  # the jobs are queued; the report is extra
            sessions = None
        return envelope(
            {"queued": True, "jobs": {"mirror": mirror, "garmin": garmin}, "sessions": sessions}
        )

    @router.get("/releases/news")
    def release_news_route(request: Request) -> dict[str, Any]:
        """The "What changed" card, once after a release (#140): the unseen releases with
        items for you; from then on the current version counts as seen. Never behind a
        share link."""
        from vibesynergy.query import release_news

        if request.scope.get("vibesynergy_share"):
            return envelope({"version": __version__, "releases": []})
        return envelope(release_news.news(engine))

    @router.get("/inbox/count")
    def inbox_count_route() -> dict[str, Any]:
        from vibesynergy.query import inbox

        return envelope(
            {
                "count": inbox.count(engine, today()),
                "unread": inbox.unread(rt, today()),
                **inbox.marks(settings.data_dir),
            }
        )

    @router.get("/gear")
    def gear_route() -> dict[str, Any]:
        return envelope(workouts.gear(engine, rt.raw, today()))

    @router.get("/gear-available")
    def gear_available_route() -> dict[str, Any]:
        """What the athlete can use (#256): the items, what is off and the periods away.
        Never behind a share link (not in share.PAGES)."""
        from vibesynergy.query import equipment_plan

        return envelope(equipment_plan.page(engine, rt.settings.data_dir, today()))

    @router.post("/gear-available")
    def gear_available_save(request: GearAvailableRequest):
        """Save it; the planned sessions of the coming days follow as one revision."""
        from vibesynergy.query import equipment_plan

        try:
            seen = None
            if request.seen_off is not None and request.seen_away is not None:
                seen = {"off": request.seen_off, "away": request.seen_away}
            chosen = (request.off, request.away)
            done = equipment_plan.save(rt, *chosen, today(), seen, request.pool_m)
            if (form := request.chat) and form.first and form.last:
                from vibesynergy.query import chat

                period = {"from": form.first.isoformat(), "to": form.last.isoformat()}
                chat.equipment_saved(engine, form.message, form.index, period)
            return envelope(done)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/plan/agreements")
    def agreements_route() -> dict[str, Any]:
        """The standing agreements about exercises, with what the form offers. Never behind a
        share link (not in share.PAGES)."""
        from vibesynergy.query import standing_agreements

        return envelope(standing_agreements.page(engine, rt.settings.data_dir))

    @router.post("/plan/agreements/preview")
    def agreements_preview(request: AgreementChange):
        """What one change would do to the planned sessions; nothing is written."""
        from vibesynergy.query import standing_agreements

        try:
            return envelope(
                standing_agreements.preview(engine, rt.settings.data_dir, request.change, today())
            )
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/plan/agreements")
    def agreements_save(request: AgreementChange):
        """Save one change; the planned sessions follow as one revision."""
        from vibesynergy.query import standing_agreements

        try:
            return envelope(standing_agreements.save(rt, request.change, today()))
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.post("/gear-default")
    def gear_default_route(request: GearDefaultRequest) -> dict[str, Any]:
        """Default gear per sport, from today on."""
        return envelope(workouts.set_gear_default(engine, request.sport, request.ref, today()))

    @router.get("/workout-gear")
    def workout_gear_route(id: str) -> dict[str, Any]:
        """The gear card on the workout page (#114): what is linked, the suggestion and why,
        what you can pick and the history. Never behind a share link."""
        from vibesynergy.query import workout_gear

        return envelope(workout_gear.page(rt, id, today()))

    @router.post("/workout-gear")
    def workout_gear_save(request: WorkoutGearRequest):
        """Link gear to the workout: one tap on the suggestion, or your own pick."""
        from vibesynergy.query import workout_gear

        try:
            workout_gear.set_gear(
                engine, rt.raw, request.id, main=request.main, extras=request.extras, today=today()
            )
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(workout_gear.page(rt, request.id, today()))

    # The workout's photos (#114, phase 6). Reading them is part of a shared Activities page
    # (``share.PAGES``); adding, removing and restoring are the owner's.
    def _media_code(exc: Exception) -> str:
        from vibesynergy.query import workout_media

        return {
            workout_media.NotAPhoto: "not_a_photo",
            workout_media.TooLarge: "too_large",
            workout_media.TooMany: "too_many",
            workout_media.NoVideoTool: "no_video_tool",
        }.get(type(exc), "invalid")

    def _media_error(exc: Exception) -> JSONResponse:
        status = 404 if isinstance(exc, LookupError) else 400
        return JSONResponse(
            status_code=status, content={"error": str(exc), "code": _media_code(exc)}
        )

    @router.get("/activity-media")
    def activity_media_route(request: Request, id: str):
        """The workout's photos; on your own portal also the removed ones and the history."""
        from vibesynergy.query import media_pull, workout_media

        shared = bool(request.scope.get("vibesynergy_share"))
        try:
            data = workout_media.photos(engine, id, shared=shared)
        except ValueError as exc:
            return JSONResponse(status_code=404, content={"error": str(exc)})
        if not shared:
            data["from"] = media_pull.readable(rt)
            data["max_mb"] = workout_media.MAX_BYTES // (1024 * 1024)
            data["max_video_mb"] = workout_media.MAX_VIDEO_BYTES // (1024 * 1024)
        return envelope(data)

    @router.get("/activity-media/photo/{media_id}")
    def activity_media_photo(request: Request, media_id: str, size: str = "display"):
        """One photo as JPEG, without the camera's metadata. Never the original file."""
        from vibesynergy.query import workout_media

        shared = bool(request.scope.get("vibesynergy_share"))
        try:
            data = workout_media.file(engine, rt.raw.blobs, media_id, size, shared=shared)
        except (LookupError, FileNotFoundError):
            return JSONResponse(status_code=404, content={"error": "no such photo"})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        # A photo's sizes never change: the browser may keep them.
        return Response(
            data,
            media_type="image/jpeg",
            headers={"cache-control": "private, max-age=31536000, immutable"},
        )

    @router.get("/activity-media/video/{media_id}")
    def activity_media_video(request: Request, media_id: str):
        """A video as MP4 without the file's metadata, served in parts (HTTP ranges) so a
        player can seek and a phone can play it. Never the original file."""
        from vibesynergy.query import video, workout_media

        shared = bool(request.scope.get("vibesynergy_share"))
        try:
            path = workout_media.video_file(engine, rt.raw.blobs, media_id, shared=shared)
        except workout_media.NotReady:
            return JSONResponse(
                status_code=503,
                content={"error": "the video is being prepared"},
                headers={"retry-after": "10"},
            )
        except (LookupError, FileNotFoundError, video.NoVideoTool, video.NotAVideo):
            return JSONResponse(status_code=404, content={"error": "no such video"})
        return FileResponse(
            path,
            media_type="video/mp4",
            headers={"cache-control": "private, max-age=31536000, immutable"},
        )

    @router.post("/activity-media/upload")
    async def activity_media_upload(request: Request, id: str):
        """Add photos and videos to the workout. They stay in VibeSynergy: Strava and Garmin
        take none from other apps.

        Disk: the request body is spooled to the temporary folder before this runs (at most
        ``MAX_UPLOAD_BYTES``), a video is copied once more there and remuxed next to it, so
        one full upload needs about 2.5 GB free there for a moment, plus what it adds to the
        blob store (the original compressed and the playable copy)."""
        from starlette.datastructures import UploadFile as FormFile

        from vibesynergy.query import video, workout_media

        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return JSONResponse(status_code=411, content={"error": "the upload has no length"})
        if int(length) > workout_media.MAX_UPLOAD_BYTES:
            mb = workout_media.MAX_UPLOAD_BYTES // (1024 * 1024)
            return JSONResponse(
                status_code=413,
                content={"error": f"upload at most {mb} MB at once", "code": "too_large"},
            )
        form = await request.form(max_files=100)
        files = [f for f in form.getlist("files") if isinstance(f, FormFile)]

        refused = (
            workout_media.NotAPhoto,
            workout_media.TooLarge,
            workout_media.TooMany,
            workout_media.NoVideoTool,
        )
        results = []
        for upload in files[:20]:
            name = (upload.filename or "photo")[:200]
            head = await upload.read(16)
            await upload.seek(0)
            try:
                if video.looks_like_video(head):
                    done = await run_in_threadpool(_add_video, upload, id)
                else:
                    data = await upload.read(workout_media.MAX_BYTES + 1)
                    done = await run_in_threadpool(
                        workout_media.add, engine, rt.raw.blobs, id, data, author="portal"
                    )
            except refused as exc:
                results.append({"file": name, "state": "refused", "code": _media_code(exc)})
                continue
            except ValueError as exc:
                return _media_error(exc)
            results.append({"file": name, **done})
        await form.close()
        return envelope({**workout_media.photos(engine, id), "results": results})

    def _add_video(upload: Any, id: str) -> dict[str, Any]:
        """A video upload goes to disk first: it can be far larger than a photo."""
        import tempfile

        from vibesynergy.query import workout_media

        with tempfile.TemporaryDirectory(prefix="vs-upload-") as tmp:
            path = Path(tmp) / "original"
            with path.open("wb") as out:
                while chunk := upload.file.read(1024 * 1024):
                    out.write(chunk)
                    if out.tell() > workout_media.MAX_VIDEO_BYTES:
                        raise workout_media.TooLarge("the video is too large")
            return workout_media.add_video(engine, rt.raw.blobs, id, path, author="portal")

    @router.post("/activity-media/remove")
    def activity_media_remove(request: WorkoutMediaChange):
        """Hide a photo in VibeSynergy; it stays on Strava and Garmin."""
        from vibesynergy.query import workout_media

        try:
            workout_media.remove(engine, request.id, request.media, author="portal")
        except (LookupError, ValueError) as exc:
            return _media_error(exc)
        return envelope(workout_media.photos(engine, request.id))

    @router.post("/activity-media/edit")
    def activity_media_edit(request: WorkoutMediaEdit):
        """Save an item's caption and/or visibility (explicit Save in the portal)."""
        from vibesynergy.query import workout_media

        try:
            change = workout_media.edit(
                engine,
                request.id,
                request.media,
                caption=request.caption,
                visibility=request.visibility,
                author="portal",
            )
        except (LookupError, ValueError) as exc:
            return _media_error(exc)
        return envelope({**workout_media.photos(engine, request.id), "change": change})

    @router.post("/activity-media/undo")
    def activity_media_undo(request: WorkoutMediaUndo):
        """Take back one caption or visibility change."""
        from vibesynergy.query import workout_media

        try:
            workout_media.undo(engine, request.id, request.change, author="portal")
        except (LookupError, ValueError) as exc:
            return _media_error(exc)
        return envelope({**workout_media.photos(engine, request.id), "change": None})

    @router.post("/activity-media/restore")
    def activity_media_restore(request: WorkoutMediaChange):
        from vibesynergy.query import workout_media

        try:
            workout_media.restore(engine, request.id, request.media, author="portal")
        except (LookupError, ValueError) as exc:
            return _media_error(exc)
        return envelope(workout_media.photos(engine, request.id))

    @router.get("/gear-map")
    def gear_map_route() -> dict[str, Any]:
        """The one-time mapping of your gear to Strava and Garmin, with suggested matches."""
        from vibesynergy.query import gear_map

        return envelope(gear_map.mapping(engine, rt.raw, today()))

    @router.post("/gear-map")
    def gear_map_save(request: GearMapRequest):
        from vibesynergy.query import gear_map

        try:
            if request.accept_suggestions:
                gear_map.accept_suggestions(engine, rt.raw, today())
            if request.choices:
                gear_map.save(engine, request.choices)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(gear_map.mapping(engine, rt.raw, today()))

    @router.post("/gear-own")
    def gear_own_save(request: GearOwnRequest):
        """Add gear of your own (or rename it): swim gear, a wetsuit, a trainer."""
        from vibesynergy.query import gear_map

        try:
            if request.ref:
                gear_map.rename_own(engine, request.ref, request.name)
                item = {"ref": request.ref, "name": request.name, "kind": request.kind}
            else:
                item = gear_map.add_own(engine, request.name, request.kind)
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})
        return envelope(item)

    @router.post("/gear/service/{service_id}/done")
    def gear_service_done(service_id: str, request: GearServiceDone) -> dict[str, Any]:
        workouts.service_done(engine, service_id, km_now=request.km_now, today=today())
        return envelope({"done": service_id})

    @router.post("/gear/service/{service_id}/remove")
    def gear_service_remove(service_id: str) -> dict[str, Any]:
        workouts.remove_service(engine, service_id)
        return envelope({"removed": service_id})

    @router.post("/gear/{ref}/service")
    def gear_service_add(ref: str, request: GearServiceAdd) -> dict[str, Any]:
        service_id = workouts.add_service(
            engine,
            unquote(ref),
            request.what,
            every_km=request.every_km,
            every_days=request.every_days,
            km_now=request.km_now,
            today=today(),
        )
        return envelope({"id": service_id})

    @router.post("/gear/{ref}")
    def gear_edit(ref: str, request: GearEdit) -> dict[str, Any]:
        try:
            return envelope(workouts.set_gear(engine, unquote(ref), **request.model_dump()))
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"error": str(exc)})

    @router.get("/search")
    def search_route(q: str = "") -> dict[str, Any]:
        """One search over activities, diary notes, coach messages, knowledge and gear."""
        from vibesynergy.query import search

        return envelope(search.search(rt, q[:200]))

    @router.get("/coach/feed")
    def coach_feed_route(
        lang: str | None = None, include_retracted: bool = False
    ) -> dict[str, Any]:
        from vibesynergy import i18n
        from vibesynergy.query import advice_view, coach_replies

        entries = coach_workouts.coach_feed(rt, include_retracted=include_retracted)
        if include_retracted:
            # The history shows a retracted entry struck through, with who, when and why (#80).
            from vibesynergy.query import coach_retract

            with engine.connect() as conn:
                coach_retract.attach(conn, entries)
        replies = coach_replies.for_entries(engine, [e["id"] for e in entries if e.get("id")])
        # A daily advice in its one view (#147): the same label, stamp and colour state as
        # its notice, the start page and the report page.
        tr = i18n.translator(lang) if lang else i18n.for_settings(rt.settings)
        try:
            shown = advice_view.views(rt, entries, tr)
        except Exception:
            shown = {}
        for entry in entries:
            entry["replies"] = replies.get(entry.get("id"), [])
            entry["advice_view"] = shown.get(entry.get("id"))
        # The sessions an advice lists, linked to their workout or activity (#181).
        advice_view.with_session_links(rt, entries)
        # A plan revision or a KB change applied without approval, as it is now: undo and
        # comments, one shape for both (#236).
        from vibesynergy.query import change_entry

        change_entry.attach(engine, entries)
        return envelope({"entries": entries})
