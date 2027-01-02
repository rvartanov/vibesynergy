"""Portal API routes: views (split from portal/api.py). Order matters: api.py
registers these modules in sequence, so routes match exactly as before."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from fastapi import Request
from fastapi.responses import Response

from vibesynergy.core.timeutil import Window
from vibesynergy.i18n import Refusal, translator
from vibesynergy.portal.api import (
    HYPNOGRAM_NIGHTS,
    MAX_SLEEP_NIGHTS,
    SLEEP_METRICS,
    SLEEP_WEEKS_AFTER_DAYS,
    TRAINING_SPORTS,
    PlanSessionChange,
    PlanWeekHoursChoice,
    PortalKit,
    ReadyPlanChoice,
    ReadyWeekChoice,
    _date,
)
from vibesynergy.query import (
    activity_effort,
    chart_ranges,
    coach,
    dashboard,
    journal,
    kb_language,
    periods,
    planning,
    readiness_parts,
    sleep_quality,
    thresholds,
    training,
    training_plan,
    views,
    workouts,
)
from vibesynergy.query import series as qs

log = logging.getLogger(__name__)

# The measured references that are about recovery; their home is Health → Recovery (#247).
RECOVERY_MARKERS = ("resting_hr", "hrv_low", "hrv_high", "hrv_week")


def recovery_markers(engine: Any, day: date) -> dict[str, Any]:
    """Resting heart rate over 60 days, the HRV normal range and HRV this week: the values
    Zones & thresholds showed as recovery markers."""
    refs = thresholds.measured(engine, day)
    return {key: refs[key] for key in RECOVERY_MARKERS}


def register(kit: PortalKit) -> None:
    router = kit.router
    rt = kit.rt
    engine = kit.engine
    settings = kit.settings
    today = kit.today
    envelope = kit.envelope

    @router.get("/weather")
    def weather_route() -> dict[str, Any]:
        """The daily forecast for the calendar's coming days: Open-Meteo for the chosen
        place or where you last trained outside, cached for an hour; empty, never an error."""
        from vibesynergy.query import activity_weather

        found = activity_weather.forecast(rt)
        where = found.get("location") or {}
        # The page needs only which place; coordinates stay out (the calendar can be shared).
        return envelope(
            {**found, "location": {"kind": where.get("kind"), "name": where.get("name")}}
        )

    @router.get("/weather/places")
    def weather_places(q: str = "", lang: str = "nl") -> dict[str, Any]:
        """Places for Settings → System → Weather on the calendar, found by name."""
        from vibesynergy.query import activity_weather

        language = lang if lang in ("nl", "en") else "nl"
        return envelope({"places": activity_weather.places(q, language)})

    def _own_plan_leads() -> None:
        """Sessions change here in VibeSynergy's plan; without one there is nothing to change."""
        from vibesynergy.query import plan_model

        if plan_model.current_plan_id(engine) is None:
            raise ValueError("There is no plan yet.")

    @router.post("/plan/session/move")
    def plan_session_move(request: PlanSessionChange) -> dict[str, Any]:
        """Move a planned session from the calendar while VibeSynergy leads."""
        from vibesynergy.query import plan_model, week_note_follow

        _own_plan_leads()
        if not request.date:
            raise ValueError("date is required")
        day = _date(request.date)
        out = week_note_follow.carry_out(
            rt,
            lambda: plan_model.move_session(
                engine,
                session_id=request.session_id,
                day=day,
                reason="moved in the calendar",
                author="portal",
            ),
        )
        plan_model.mirror_soon(rt.jobs)
        return envelope(out)

    @router.post("/plan/session/skip")
    def plan_session_skip(request: PlanSessionChange) -> dict[str, Any]:
        """Take a planned session out of the plan from the calendar."""
        from vibesynergy.query import plan_model, week_note_follow

        _own_plan_leads()
        out = week_note_follow.carry_out(
            rt,
            lambda: plan_model.skip_session(
                engine,
                session_id=request.session_id,
                reason="skipped in the calendar",
                author="portal",
            ),
        )
        plan_model.mirror_soon(rt.jobs)
        return envelope(out)

    @router.post("/plan/session/put-back")
    def plan_session_put_back(request: PlanSessionChange) -> dict[str, Any]:
        """Put a skipped session back in the plan as it was before the skip (#330)."""
        from vibesynergy.query import plan_model, week_note_follow

        _own_plan_leads()
        out = week_note_follow.carry_out(
            rt,
            lambda: plan_model.put_back_session(
                engine,
                session_id=request.session_id,
                reason="put back in the calendar",
                author="portal",
                today=today(),
            ),
        )
        plan_model.mirror_soon(rt.jobs)
        return envelope(out)

    @router.post("/plan/week/hours-choice")
    def plan_week_hours_choice(body: PlanWeekHoursChoice, http: Request) -> dict[str, Any]:
        """The athlete's choice on a week whose hours target and feasible hours differ (#679
        P04): ``target`` moves the target to what the week can hold (one revision with undo),
        ``keep`` leaves the week as it is and remembers that for that week."""
        from vibesynergy.portal import prefs
        from vibesynergy.query import horizon, plan_model, plan_week_choice, week_note_follow

        _own_plan_leads()
        day = today()
        done = week_note_follow.carry_out(
            rt,
            lambda: plan_week_choice.choose(
                engine,
                settings.data_dir,
                monday=_date(body.monday),
                choice=body.choice,
                today=day,
                horizon_end=horizon.window(settings.data_dir, day)[1],
                language=kb_language.for_request(http, settings),
            ),
        )
        if body.choice == "keep":
            kept = dict(prefs.load(settings.data_dir).get("plan_hours_kept") or {})
            kept[done["monday"]] = done["kept"]
            prefs.save(settings.data_dir, {"plan_hours_kept": kept})
        else:
            plan_model.mirror_soon(rt.jobs)
        return envelope(done)

    @router.get("/plan/group-trainings")
    def plan_group_trainings(start: str | None = None, end: str | None = None) -> dict[str, Any]:
        """RunSynergy group trainings matched to "Training geven" sessions, with the
        workout built from each (state proposed, adopted or cancelled). Default: today
        and the next 14 days."""
        from vibesynergy.query import group_training

        first = _date(start) if start else today()
        last = _date(end) if end else first + timedelta(days=14)
        if last < first or (last - first).days > 62:
            raise ValueError("choose a period of at most two months")
        from vibesynergy.core.timeutil import local_now
        from vibesynergy.query import plan_changes

        found = group_training.proposals(
            engine,
            first,
            last,
            now=local_now(settings.timezone),
            language=plan_changes.plan_language(rt.settings.data_dir),
        )
        return envelope({"proposals": sorted(found.values(), key=lambda p: p["date"])})

    @router.post("/plan/session/group-training")
    def plan_session_group_training(request: PlanSessionChange) -> dict[str, Any]:
        """Adopt the RunSynergy workout for a "Training geven" session. A group training
        not in the plan (an optional fixed moment, #275) is added, and the AI coach's replan
        is queued for that week (``tune``)."""
        from vibesynergy.coach_runner import replan
        from vibesynergy.query import group_training, plan_changes, plan_model

        _own_plan_leads()
        out = group_training.adopt(
            engine,
            request.session_id,
            author="portal",
            language=plan_changes.plan_language(rt.settings.data_dir),
        )
        plan_model.mirror_soon(rt.jobs)
        if out.get("adds"):
            try:
                out["replan"] = replan.queue_moment(
                    rt, day=_date(out["date"]), name=str(out.get("name") or "")
                )
            except Exception:  # the adoption itself stands
                log.exception("queueing the week's replan after adopting failed")
                out["replan"] = {"queued": False, "why": "error"}
        return envelope(out)

    @router.get("/activity-weather")
    def activity_weather_route(id: str, lang: str = "en") -> dict[str, Any]:
        """The weather of one outdoor session, or null indoors and when unknown."""
        from vibesynergy.query import activity_weather

        return envelope(activity_weather.for_activity(rt, id, lang))

    @router.get("/activity-efforts")
    def activity_efforts_route(id: str) -> dict[str, Any]:
        """The best stretches inside one activity: a run's fastest time per distance and
        the best average power per duration, from its stored stream."""
        from vibesynergy.query import activity_efforts

        return envelope(activity_efforts.for_activity(engine, rt.parquet, id))

    @router.get("/activity-efforts-before")
    def activity_efforts_before_route(id: str) -> dict[str, Any]:
        """What to compare those stretches with: the best of the same sport in the 90 days
        before. Not behind a share link: it tells about other activities."""
        from vibesynergy.query import activity_efforts

        return envelope(activity_efforts.best_before(engine, rt.parquet, id))

    @router.get("/schedule/weather")
    def schedule_weather(date: str, lang: str = "en") -> dict[str, Any]:
        """The weather of each outdoor session on one day: Garmin's, else Open-Meteo
        at its start and hour. Indoor sessions have none."""
        from vibesynergy.query import activity_weather

        day = _date(date)
        return envelope({"date": date, "activities": activity_weather.for_day(rt, day, lang)})

    @router.get("/planning")
    def planning_page(
        week: str | None = None, range: int = 90, week_only: bool = False
    ) -> dict[str, Any]:
        """Planning & progress page: the chosen week against the plan, the trend over
        the weeks and phases, fitness (intervals.icu's), the projection to each race, and
        the plan itself (weeks, phases, races, the plan horizon's days). ``week_only``: only
        the plan and its watch check, for the week and day view on Today and Calendar, which
        do not show the trend, the fitness or the projection."""
        chosen = None
        if week:
            try:
                chosen = date.fromisoformat(week)
            except ValueError as exc:
                raise ValueError("week must be a date (YYYY-MM-DD)") from exc
        from vibesynergy.portal import prefs
        from vibesynergy.query import horizon

        upcoming_days = prefs.horizon_days(settings.data_dir)
        if week_only:
            data = {
                "today": str(today()),
                "plan": training_plan.overview(engine, today(), upcoming_days),
            }
        else:
            data = planning.page(
                engine,
                rt.raw,
                today(),
                week=chosen,
                athlete=settings.athlete,
                fitness_days=range,
                parquet=rt.parquet,
                upcoming_days=upcoming_days,
            )
        # Are the coming days on the Garmin? The dashboard's warnings link here.
        # Only with a plan and a connected Garmin: without either there is nothing to check.
        guard = horizon.for_runtime(rt, today())
        on_garmin = bool(guard and guard.get("has_plan") and rt.registry.source_enabled("garmin"))
        data["horizon"] = guard if on_garmin else None
        from vibesynergy.query import plan_model

        data["plan_source"] = plan_model.source(engine)  # always vibesynergy (#111)
        # Weeks whose hours target is not what their sessions can hold, for the week view's
        # one quiet line (#679 P04); only the chosen week is read.
        from vibesynergy.query import plan_week_choice

        if chosen is not None:
            wanted = [w for w in data["plan"]["weeks"] if w["start"] == str(chosen)]
            plan_week_choice.annotate(
                engine,
                settings.data_dir,
                wanted,
                prefs.load(settings.data_dir).get("plan_hours_kept"),
            )
        if week_only:
            return envelope(data)
        # The coming days' sessions can be moved and skipped while VibeSynergy leads (#247).
        data["plan_editable"] = plan_model.current_plan_id(engine) is not None
        # RunSynergy workouts that wait for a yes, with their day (#113).
        from vibesynergy.core.timeutil import local_now
        from vibesynergy.query import group_training, plan_changes

        data["group_trainings"] = group_training.waiting(
            engine,
            today(),
            local_now(settings.timezone),
            language=plan_changes.plan_language(rt.settings.data_dir),
        )
        return envelope(data)

    @router.get("/race-predictions")
    def race_predictions_page() -> dict[str, Any]:
        """Fitness → Form: predicted race times for 5 km to 50 km (``race_predictions``)."""
        from vibesynergy.query import race_predictions

        return envelope(race_predictions.race_predictions(engine, rt.parquet, today()))

    @router.get("/form")
    def form_page(
        range: int = 90,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        """Training → Form: fitness, fatigue and form and the projection to the races. The
        page's period (``period`` or ``start``/``end``, #296) sets the past the chart shows;
        ``range`` (days) is the older way, still used by the Form tile on Today."""
        window = None
        if period or start or end:
            window = periods.resolve(period, start, end, today=today(), default="last_3m")
            first = qs.first_date(engine, ["activity.count"])
            if first and window.start < first <= window.end:
                window = Window(first, window.end)
        return envelope(
            planning.form(
                engine,
                rt.raw,
                today(),
                athlete=settings.athlete,
                fitness_days=range,
                parquet=rt.parquet,
                window=window,
            ),
            **({"period": {"start": str(window.start), "end": str(window.end)}} if window else {}),
        )

    @router.get("/season-chart")
    def season_chart_page(
        around: str | None = None, before: int = 4, after: int = 4, fitness: bool = False
    ) -> dict[str, Any]:
        """The season chart (#1191): per week the plan and what was done, per sport. ``around``
        (a day) with ``before`` and ``after``: only so many weeks beside it, for the calendar
        and the Ahead tile. ``fitness``: only the fitness at the end of each of those weeks."""
        from vibesynergy.query import season_chart

        if not (0 <= before <= 26 and 0 <= after <= 26):
            raise ValueError("before and after are 0 to 26 weeks")
        ask: dict[str, Any] = {
            "around": _date(around) if around else None,
            "before": before,
            "after": after,
            "raw": rt.raw,
            "parquet": rt.parquet,
            "athlete": settings.athlete,
        }
        if fitness:
            return envelope(season_chart.fitness_line(engine, today(), **ask))
        return envelope(season_chart.season(engine, today(), data_dir=settings.data_dir, **ask))

    def _ready_choice(start: str | None, race: str | None, days: list[int], long_day: int) -> Any:
        from vibesynergy.query import ready_plans

        if any(d < 0 or d > 6 for d in days) or not 0 <= long_day <= 6:
            raise ValueError("days are weekdays, 0 (Monday) to 6")
        return ready_plans.Choice(
            days=tuple(sorted(set(days))),
            long_day=long_day,
            start=_date(start) if start else None,
            race=_date(race) if race else None,
        )

    @router.get("/plan/ready")
    def ready_plan_list(
        days: str = "1,3,5,6",
        long_day: int = 5,
        start: str | None = None,
        race: str | None = None,
        lang: str = "nl",
    ) -> dict[str, Any]:
        """The ready-made plans (#430), each with why it does not fit these choices."""
        from vibesynergy.query import ready_plans

        chosen = [int(d) for d in days.split(",") if d.strip()]
        choice = _ready_choice(start, race, chosen, long_day)
        lang = "en" if lang == "en" else "nl"
        found = ready_plans.catalogue(engine, settings.data_dir, today(), choice, lang)
        race_ahead = ready_plans.main_race(engine, today())
        return envelope({"plans": found, "today": today().isoformat(), "race": race_ahead})

    def _ready(body: ReadyPlanChoice, *, dry_run: bool) -> dict[str, Any]:
        from vibesynergy.query import ready_plans

        lang = "en" if body.lang == "en" else "nl"
        choice = _ready_choice(body.start, body.race, body.days, body.long_day)
        if body.plan not in ready_plans.offered():
            raise ValueError("This ready-made plan is not there to choose.")
        try:
            return ready_plans.apply(
                engine,
                settings.data_dir,
                today(),
                body.plan,
                choice,
                author="portal",
                reason=translator(lang)("Ready-made plan put in the calendar"),
                lang=lang,
                dry_run=dry_run,
            )
        except ready_plans.Unfit as exc:
            raise ValueError(str(exc)) from None

    @router.post("/plan/ready/preview")
    def ready_plan_preview(body: ReadyPlanChoice) -> dict[str, Any]:
        """What a ready-made plan would put in the calendar; nothing is written."""
        return envelope(_ready(body, dry_run=True))

    @router.post("/plan/ready/apply")
    def ready_plan_apply(body: ReadyPlanChoice) -> dict[str, Any]:
        """Put a ready-made plan in the calendar, as one plan revision with undo."""
        from vibesynergy.query import plan_model

        done = _ready(body, dry_run=False)
        plan_model.mirror_soon(rt.jobs)
        return envelope(done)

    def _ready_week_done() -> str | None:
        from vibesynergy.portal import prefs

        return prefs.load(settings.data_dir).get("ready_week_done")

    @router.get("/plan/ready/week")
    def ready_week() -> dict[str, Any]:
        """The week of walking and running to choose about, or none."""
        from vibesynergy.query import ready_steps

        return envelope({"question": ready_steps.question(engine, today(), _ready_week_done())})

    @router.post("/plan/ready/week")
    def ready_week_choose(body: ReadyWeekChoice) -> dict[str, Any]:
        """Go on, do the week again or go a week back; the last two are one plan revision."""
        from vibesynergy.portal import prefs
        from vibesynergy.query import plan_model, ready_steps

        lang = "en" if body.lang == "en" else "nl"
        done = ready_steps.choose(
            engine,
            settings.data_dir,
            today(),
            monday=body.monday,
            choice=body.choice,
            author="portal",
            reason=translator(lang)(
                "A week again" if body.choice == ready_steps.AGAIN else "A week back"
            ),
            lang=lang,
            answered=_ready_week_done(),
        )
        if done["revision"] is None:
            prefs.save(settings.data_dir, {"ready_week_done": done["monday"]})
        else:
            plan_model.mirror_soon(rt.jobs)
        return envelope(done)

    @router.get("/plan/builder/draft")
    def plan_builder_draft() -> dict[str, Any]:
        """A first plan from the builder's settings: nothing is written."""
        from vibesynergy.query import plan_builder

        return envelope(plan_builder.draft(engine, settings.data_dir, today()))

    @router.get("/plan/builder")
    def plan_builder_settings(request: Request) -> dict[str, Any]:
        """The plan builder's settings, the current plan as defaults. The first read after
        the update turns the fixed moments into repeating events (#424, ``converted``)."""
        from vibesynergy.query import fixed_events, plan_builder

        converted = fixed_events.convert(engine, settings.data_dir, today())
        found = plan_builder.settings(
            engine, settings.data_dir, today(), kb_language.for_request(request, settings)
        )
        return envelope({**found, "converted": converted})

    @router.get("/plan/booklet")
    def plan_booklet(lang: str = "nl") -> Response:
        """The coach booklet: the plan on paper, readable without VibeSynergy."""
        from vibesynergy.query import booklet

        lang = "nl" if lang == "nl" else "en"
        page = booklet.render(booklet.data(engine, today(), settings.data_dir, lang), lang)
        return Response(page, media_type="text/html; charset=utf-8")

    @router.get("/plan/export.csv")
    def plan_export() -> Response:
        """The plan as CSV: week notes and sessions, for a spreadsheet."""
        from vibesynergy.query import plan_model

        return Response(
            plan_model.export_csv(engine),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="plan-{today()}.csv"'},
        )

    @router.get("/plan/export.xlsx")
    def plan_export_xlsx(lang: str = "nl") -> Response:
        """The plan as an Excel file (in place of the Google Sheet)."""
        from vibesynergy.query import plan_export

        return Response(
            plan_export.xlsx(
                plan_export.rows(engine),
                "en" if lang == "en" else "nl",
                plan_export.extras(
                    engine, today(), "en" if lang == "en" else "nl", settings.data_dir
                ),
            ),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="plan-{today()}.xlsx"'},
        )

    @router.get("/plan/export.pdf")
    def plan_export_pdf(lang: str = "nl") -> Response:
        """The plan as a PDF to keep or print, week by week."""
        from vibesynergy.query import plan_export

        return Response(
            plan_export.pdf(
                plan_export.rows(engine),
                "en" if lang == "en" else "nl",
                sections=plan_export.extras(
                    engine, today(), "en" if lang == "en" else "nl", settings.data_dir
                ),
            ),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="plan-{today()}.pdf"'},
        )

    @router.get("/training")
    def training_page(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        sport: str | None = None,
        load: str = "vibesynergy",
        include_coaching: bool = True,
    ) -> dict[str, Any]:
        """Training page: load (CTL/ATL/TSB), weekly volume per sport, time in heart-rate,
        power and pace zones, and fitness markers; the same functions as the MCP training tools."""
        if sport and sport not in TRAINING_SPORTS:
            raise ValueError(f"sport must be one of {', '.join(TRAINING_SPORTS)}")
        span = periods.resolve(period, start, end, today=today(), default="last_90d")
        first = qs.first_date(engine, ["activity.count"])
        if first and span.start < first <= span.end:
            span = Window(first, span.end)
        granularity = "week" if len(span) <= 400 else "month"
        zone_kinds = {
            kind: views.intensity_distribution(
                engine,
                span,
                basis=kind,
                include_coaching=include_coaching,
                parquet=rt.parquet,
                athlete=settings.athlete,
            )
            for kind in ("hr", "power", "pace")
        }
        load_payload = training.training_load(
            engine,
            span,
            sport=sport,
            load=load,
            athlete=settings.athlete,
            include_coaching=include_coaching,
            raw=rt.raw,
            parquet=rt.parquet,
        )
        # The Form tile matches the dashboard when this view ends today.
        if sport is None and load == "vibesynergy" and include_coaching and span.end == today():
            snapshot = training.current_load(rt, today())
            load_payload["today"] = snapshot
            if load_payload.get("current"):
                for key in ("ctl", "atl", "tsb", "form", "form_zone", "form_pct", "ctl_ramp_7d"):
                    load_payload["current"][key] = snapshot[key]
        return envelope(
            {
                "load": load_payload,
                "volume": training.volume(
                    engine, span, granularity=granularity, include_coaching=include_coaching
                ),
                "granularity": granularity,
                "zones": zone_kinds["hr"],
                "zone_kinds": zone_kinds,
                "fitness": training.fitness(engine, span),
            },
            period={"start": str(span.start), "end": str(span.end)},
        )

    def _shares_coach(request: Request) -> bool:
        link = request.scope.get("vibesynergy_share")
        return link is None or link.allows("GET", "/daily-coaching")

    @router.get("/dashboard")
    def dashboard_page(request: Request, lang: str = "en") -> dict[str, Any]:
        """Dashboard: verdict, needs attention, plan and race, this week, trends, injuries;
        its sentences in the portal's language."""
        data = dashboard.dashboard(
            engine,
            today(),
            timezone=settings.timezone,
            athlete=settings.athlete,
            sources=rt.registry.enabled_ids(),
            gear=workouts.gear(engine, rt.raw, today())["gear"],
            tr=translator(lang),
            include_calendar=not request.scope.get("vibesynergy_share"),
            rt=rt,
            # A share link shows the AI coach's words only when it shares the coach.
            allow_ai=_shares_coach(request),
        )
        # The assessment panel still reads advice once. This is only the shared profile
        # identity, so dashboard, activity advice, publication and daily reviews match.
        data["active_profile"] = coach.profile_binding(
            coach.snapshot(engine, raw=rt.raw, timezone=settings.timezone)
        )
        completed = data.get("completed")
        if isinstance(completed, dict) and isinstance(completed.get("activities"), list):
            week = (data.get("plan") or {}).get("week")
            activity_effort.attach_full(
                engine,
                rt.raw,
                completed["activities"],
                activity_effort.planned_by_group(week if isinstance(week, list) else []),
                suggest=True,
            )
        return envelope(data)

    def weekly_span(span: Window) -> tuple[Window, bool]:
        """For Recovery & sleep, which asks for ``weeks``: a long period from its first value,
        and whether it is still long enough for averages per week. One answer for both of the
        page's reads, so its charts never mix days and weeks."""
        if len(span) <= SLEEP_WEEKS_AFTER_DAYS:
            return span, False
        first = qs.first_date(engine, [*views.RECOVERY_WEEK_METRICS, *SLEEP_METRICS])
        if first and span.start < first <= span.end:
            span = Window(first, span.end)
        if len(span) > MAX_SLEEP_NIGHTS:
            raise Refusal("Choose at most {n} days.", n=MAX_SLEEP_NIGHTS)
        return span, len(span) > SLEEP_WEEKS_AFTER_DAYS

    @router.get("/recovery")
    def recovery_page(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        weeks: bool = False,
    ) -> dict[str, Any]:
        """Health → Recovery: HRV with your normal band, resting heart rate, readiness,
        Body Battery and stress per day (vibesynergy_recovery's series), the recovery markers
        your AI coach reads (resting heart rate over 60 days, the HRV normal range, HRV this
        week; #247, from Zones & thresholds) and the morning check-ins (shown in the Diary).
        With ``weeks``, as the page asks, the check-ins are left out and a period over
        SLEEP_WEEKS_AFTER_DAYS gives averages per week (``by`` is "week")."""
        span = periods.resolve(period, start, end, today=today(), default="last_28d")
        by_week = False
        if weeks:
            span, by_week = weekly_span(span)
        elif len(span) > 400:
            raise Refusal("Choose at most {n} days.", n=400)
        data: dict[str, Any]
        if by_week:
            data = {"by": "week", **views.recovery_weeks(engine, span)}
        else:
            data = {"series": views.recovery(engine, span)}
        if not weeks:
            data["checkins"] = journal.checkins(
                engine, span, newest_first=True, with_updated_at=False
            )
        return envelope(
            {
                **data,
                "markers": recovery_markers(engine, today()),
                # Today's readiness in its parts, and which count after the sleep check (#125).
                "readiness_parts": readiness_parts.for_day(
                    engine, today(), sleep_quality.night(engine, rt.raw, today(), settings.timezone)
                ),
                # Where resting heart rate and readiness cross a limit, for the charts (#218).
                "ranges": chart_ranges.daily(engine, span.end),
            },
            period={"start": str(span.start), "end": str(span.end)},
        )

    @router.get("/sleep")
    def sleep_page(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        lang: str = "en",
        weeks: bool = False,
    ) -> dict[str, Any]:
        """Sleep page: every night with its stages (hypnograms), regularity, and the nightly
        metrics as a series; the same query as the MCP tool vibesynergy_sleep. With ``weeks``
        a period over SLEEP_WEEKS_AFTER_DAYS gives averages per week (``by`` is "week")."""
        span = periods.resolve(period, start, end, today=today(), default="last_28d")
        by_week = False
        if weeks:
            span, by_week = weekly_span(span)
        first = None if by_week else qs.first_date(engine, ["sleep.duration"])
        if first and span.start < first <= span.end:
            span = Window(first, span.end)
        if len(span) > MAX_SLEEP_NIGHTS:
            raise Refusal("Choose at most {n} days.", n=MAX_SLEEP_NIGHTS)
        how: dict[str, Any] = {
            "timezone": settings.timezone,
            "raw": rt.raw,
            "tr": translator(lang),
        }
        if by_week:
            data = views.sleep_weeks(engine, span, SLEEP_METRICS, **how)
        else:
            data = views.sleep(engine, span, stages=len(span) <= HYPNOGRAM_NIGHTS, **how)
            data["series"] = qs.series(
                engine,
                SLEEP_METRICS,
                span,
                granularity="day" if len(span) <= 120 else "week",
                max_points=400,
            )
        # Where a night is short, for the chart (#218).
        data["ranges"] = chart_ranges.daily(engine, span.end)
        return envelope(data, period={"start": str(span.start), "end": str(span.end)})
