"""Portal API routes: data (split from portal/api.py). Order matters: api.py
registers these modules in sequence, so routes match exactly as before."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import Query, Request
from fastapi.responses import JSONResponse

from vibesynergy import dropfolder, history, imports, uploads
from vibesynergy.core.timeutil import Window
from vibesynergy.i18n import Refusal, translator
from vibesynergy.portal.api import (
    WRONG_ARCHIVE,
    BodySizesEntry,
    CheckinRequest,
    DraftRequest,
    InjuryEntryRequest,
    InjuryRequest,
    LimitRequest,
    ManualEntry,
    ManualUndo,
    NoteRequest,
    PortalKit,
    SleepIncompleteRequest,
    UploadFinish,
    _date,
)
from vibesynergy.query import (
    body_sizes,
    chart_ranges,
    journal,
    limits,
    manual_entries,
    periods,
    views,
)
from vibesynergy.query import series as qs

# How many days of pain log (and of training next to it) Health → Complaints shows.
INJURY_DAYS = 120


def injury_choices() -> dict[str, Any]:
    """What the form that logs pain or adds a complaint offers."""
    return {
        "body_parts": journal.BODY_PARTS,
        "sides": journal.SIDES,
        "kinds": journal.KINDS,
        "illnesses": journal.ILLNESSES,  # the quick "I'm ill" choices (#461)
        "statuses": journal.STATUSES,
        "timings": journal.TIMINGS,
        # The pattern of the pain (#328).
        "frequencies": journal.FREQUENCIES,
        "durations": journal.DURATIONS,
        "characters": journal.CHARACTERS,
        "courses": journal.COURSES,
    }


def register(kit: PortalKit) -> None:
    router = kit.router
    rt = kit.rt
    engine = kit.engine
    settings = kit.settings
    today = kit.today
    envelope = kit.envelope
    diary_changed = kit.diary_changed

    @router.post("/history/uploads/{upload_id}")
    async def history_upload_chunk(upload_id: str, offset: int, request: Request) -> Any:
        """One chunk, as the request body, at ``offset``; a mismatch answers 409 with where
        the upload really is."""
        try:
            return envelope(await uploads.append(settings, upload_id, offset, request.stream()))
        except uploads.OffsetMismatch as exc:
            return JSONResponse({"error": str(exc), "received": exc.received}, status_code=409)

    @router.post("/history/uploads/{upload_id}/finish")
    def history_upload_finish(
        upload_id: str, request: UploadFinish | None = None, lang: str | None = None
    ) -> dict[str, Any]:
        """The upload is complete: check it's an account export (the one the page asked for,
        when it names one), then import it."""
        path = uploads.finish(settings, upload_id)
        kind = imports.archive_kind(path)
        expect = request.expect if request else None
        if kind is None or (expect and kind != expect):
            dropfolder.delete_archive(settings, path)
            if expect:
                raise ValueError(translator(lang)(WRONG_ARCHIVE[expect]))
            raise Refusal(
                "{file} isn't a Garmin or Strava account export; activity files go under "
                "Import files",
                file=path.name,
            )
        return envelope(history.start_archive(rt, path, kind))

    @router.post("/history/uploads/{upload_id}/cancel")
    def history_upload_cancel(upload_id: str) -> dict[str, Any]:
        uploads.cancel(settings, upload_id)
        return envelope({"cancelled": upload_id})

    # After the upload routes: /history/uploads/<id> must not be taken for a run id.
    @router.post("/history/{fill_id}/{action}")
    def history_act(fill_id: int, action: str) -> dict[str, Any]:
        """pause | resume | cancel | retry (fetch the partial months again)."""
        return envelope(history.act(rt, fill_id, action))

    # Diary: notes, check-in, injuries.

    @router.get("/injuries")
    def injuries_page(lang: str = "en") -> dict[str, Any]:
        """Health → Complaints (#247): open ones first with their pain log and warnings,
        then resolved ones (the same as vibesynergy_injuries), the daily training load and
        time of the pain log's days for the pain chart, and the choices of the form that adds
        a complaint."""
        tdy = today()
        items = journal.injuries(
            engine, tdy, include_resolved=True, days=INJURY_DAYS, tr=translator(lang)
        )
        # The pain chart puts each day's pain next to the training of that day.
        span = Window(tdy - timedelta(days=INJURY_DAYS - 1), tdy)
        load = qs.series(
            engine,
            ["activity.load", "activity.duration"],
            span,
            granularity="day",
            max_points=10_000,
        )
        return envelope(
            {
                "injuries": items,
                # Limits (#332): lasting conditions to train around, with their history.
                "limits": limits.listing(engine, tdy, tr=translator(lang)),
                "load": {"columns": load["columns"], "rows": load["rows"]},
                # Where pain crosses the safety floor's limits, for the pain chart (#218).
                "pain_range": chart_ranges.pain(),
                "choices": injury_choices(),
                "note": journal.NOT_A_DIAGNOSIS,
            },
            period={"start": str(span.start), "end": str(span.end)},
        )

    @router.get("/diary")
    def diary(
        http: Request,
        period: str = "last_28d",
        start: str | None = None,
        end: str | None = None,
        q: str | None = None,
        kind: str | None = None,
        months: Annotated[int | None, Query(ge=1, le=12)] = None,
        before: date | None = None,
        since: date | None = None,
        lang: str = "en",
    ) -> dict[str, Any]:
        """The Diary page: the whole day, not just what you wrote down. Notes and check-ins in
        the period, the workouts that happened (linking back to each activity), injuries (open
        ones, and those resolved in the period) with their pain log, and daily training load
        and time to show pain next to what was done.

        With ``months`` (or ``before`` or ``since``) only a part of the period: its newest
        months, those before the day ``before``, or everything from the day ``since`` on.
        ``part`` says which days it covers and whether there is more; injuries and load, which
        the page does not show, are left out."""
        tdy = today()
        if start and end and start > end:
            raise ValueError("Choose a valid date range (start on or before end)")
        span = periods.resolve(period, start, end, today=tdy, default="last_28d")
        if q and q.strip():
            # A search (#336): only the diary's own entries that contain the words.
            if kind not in (None, "", "note", "checkin"):
                raise ValueError("kind is note or checkin")
            found = journal.search_entries(engine, span, q[:200], kind)
            return envelope(
                {
                    **found,
                    "days": {},
                    "events": [],
                    "injuries": [],
                    "load": {"columns": [], "rows": []},
                    "query": q.strip()[:200],
                    "choices": {"tags": journal.SUGGESTED_TAGS, "checkin": journal.CHECKIN_FIELDS},
                    "note": journal.NOT_A_DIAGNOSIS,
                },
                period={"start": str(span.start), "end": str(span.end)},
            )
        from vibesynergy.query import diary_days, diary_parts

        # The day's health numbers only for whoever may see them anyway: the athlete, or a
        # share link that also shows the metrics (a diary-only link gets none).
        link = http.scope.get("vibesynergy_share")
        sees_numbers = link is None or link.allows("GET", "/series")

        def feed(window: Window) -> dict[str, Any]:
            days = (
                diary_days.day_numbers(
                    engine,
                    window,
                    period_start=span.start,
                    athlete=getattr(settings, "athlete", None),
                    raw=getattr(rt, "raw", None),
                    parquet=getattr(rt, "parquet", None),
                )
                if sees_numbers
                else {}
            )
            return {
                "days": days,
                "notes": journal.notes(engine, span, part=window if window != span else None),
                "checkins": journal.checkins(engine, window),
                "events": views.activities(engine, window, sort="date", limit=5000)["activities"],
            }

        shared = {
            "choices": {
                "tags": journal.SUGGESTED_TAGS,
                "checkin": journal.CHECKIN_FIELDS,
                **injury_choices(),
            },
            "note": journal.NOT_A_DIAGNOSIS,
        }
        whole = {"start": str(span.start), "end": str(span.end)}
        if months or before or since:
            part = diary_parts.choose(engine, span, months=months or 1, before=before, since=since)
            return envelope(
                {
                    **(
                        feed(part.window)
                        if part
                        else {"days": {}, "notes": [], "checkins": [], "events": []}
                    ),
                    "part": {
                        "from": str(part.start if part else span.start),
                        "more": bool(part and part.more),
                    },
                    **shared,
                },
                period=whole,
            )
        items = [
            i
            for i in journal.injuries(
                engine, tdy, include_resolved=True, days=len(span), tr=translator(lang)
            )
            if i["status"] != "resolved" or (i["resolved_on"] or "") >= str(span.start)
        ]
        load = qs.series(
            engine,
            ["activity.load", "activity.duration"],
            span,
            granularity="day",
            max_points=10_000,
        )
        return envelope(
            {
                **feed(span),
                "injuries": items,
                "load": {"columns": load["columns"], "rows": load["rows"]},
                **shared,
            },
            period=whole,
        )

    @router.post("/diary/note")
    def diary_note(request: NoteRequest) -> dict[str, Any]:
        """Add a note; or, with ``id``, change or delete one. When switched on, the day's
        notes are then copied to intervals.icu, only if they stay private there."""
        from vibesynergy.query import icu_notes

        days: set[date] = set()
        if request.id:
            days.add(date.fromisoformat(journal.get_note(engine, request.id)["start_date"]))
        reply = _diary_note(request)
        saved = reply["data"]
        if isinstance(saved, dict) and saved.get("start_date"):
            days.add(date.fromisoformat(saved["start_date"]))
        icu_notes.schedule(engine, settings.data_dir, days)
        return reply

    def _diary_note(request: NoteRequest) -> dict[str, Any]:
        if request.id:
            if request.delete:
                journal.delete_note(engine, request.id)
                return diary_changed({"deleted": request.id})
            return diary_changed(
                journal.edit_note(
                    engine,
                    request.id,
                    text=request.text,
                    tags=request.tags,
                    start=_date(request.date) if request.date else None,
                    end=_date(request.end) if request.end else None,
                )
            )
        if request.text is None:
            raise ValueError("text is empty")
        group = views.resolve_activity(engine, request.activity_id) if request.activity_id else None
        return diary_changed(
            journal.add_note(
                engine,
                text=request.text,
                start=_date(request.date) if request.date else today(),
                end=_date(request.end) if request.end else None,
                tags=request.tags,
                activity_id=group,
                source="portal",
            )
        )

    @router.post("/diary/draft")
    def diary_draft(request: DraftRequest) -> dict[str, Any]:
        """The AI coach's draft of an entry from the athlete's words (#463): a note with tags,
        a complaint, an illness or a calendar item, to read and save with one tap. Nothing is
        stored; the answer says why when there is no draft (``off``, ``budget`` or
        ``failed``)."""
        from vibesynergy.coach_runner import diary_draft as drafting

        context = None
        if request.day:
            try:
                context = date.fromisoformat(request.day)
            except ValueError:
                context = None
        return envelope(
            drafting.draft(rt, request.text, today(), request.hint, context_day=context)
        )

    @router.post("/diary/checkin")
    def diary_checkin(request: CheckinRequest) -> dict[str, Any]:
        when = _date(request.date) if request.date else today()
        if when > today():
            raise Refusal("the date is in the future", at="date")
        scores = request.model_dump(exclude={"date"})
        return diary_changed(journal.set_checkin(engine, when, **scores))

    def _manual_day(request: ManualEntry | BodySizesEntry) -> str:
        day = request.date or today().isoformat()
        if _date(day) > today():
            raise Refusal("the date is in the future", at="date")
        if _date(day).year < 1900:  # a slip in the year, not a measurement
            raise Refusal("the date is too long ago", at="date")
        return day

    @router.post("/manual/weight")
    def manual_weight(request: ManualEntry) -> dict[str, Any]:
        """Quick add: a weigh-in typed in by hand; the answer's ``id`` undoes it."""
        return diary_changed(
            manual_entries.add_weight(
                rt, day=_manual_day(request), clock=request.time, kg=request.kg
            )
        )

    @router.post("/manual/blood-pressure")
    def manual_blood_pressure(request: ManualEntry) -> dict[str, Any]:
        """Quick add: a blood pressure reading (mmHg) with an optional pulse."""
        return diary_changed(
            manual_entries.add_blood_pressure(
                rt,
                day=_manual_day(request),
                clock=request.time,
                systolic=request.systolic,
                diastolic=request.diastolic,
                pulse=request.pulse,
            )
        )

    @router.post("/manual/sizes")
    def manual_sizes(request: BodySizesEntry) -> dict[str, Any]:
        """Girths (cm) and skinfolds (mm) of one time of measuring; ``id`` changes an entry."""
        return diary_changed(
            body_sizes.save(
                rt,
                day=_manual_day(request),
                clock=request.time,
                values=request.values,
                entry_id=request.id,
                added=request.added,
            )
        )

    @router.post("/manual/sizes/remove")
    def manual_sizes_remove(request: ManualUndo) -> dict[str, Any]:
        """Delete one time of measuring; ``before`` in the answer puts it back."""
        return diary_changed(body_sizes.remove(rt, request.id))

    @router.post("/manual/activity")
    def manual_activity(request: ManualEntry) -> dict[str, Any]:
        """Quick add: an activity that was done, typed in by hand."""
        return diary_changed(
            manual_entries.add_activity(
                rt,
                day=_manual_day(request),
                clock=request.time,
                sport=request.sport,
                name=request.name,
                minutes=request.minutes,
                distance_km=request.distance_km,
            )
        )

    @router.post("/manual/undo")
    def manual_undo(request: ManualUndo) -> dict[str, Any]:
        """Take a quick-add entry away again."""
        return diary_changed({"removed": manual_entries.remove(rt, request.id)})

    @router.post("/diary/sleep-incomplete")
    def diary_sleep_incomplete(request: SleepIncompleteRequest) -> dict[str, Any]:
        """The athlete's choice on the night ending on ``date`` (#53, #100): incomplete
        (true), "it's right" (false, beats the automatic sleep check) or undo (null)."""
        when = _date(request.date) if request.date else today()
        if when > today():
            raise Refusal("the date is in the future", at="date")
        return diary_changed(journal.set_sleep_incomplete(engine, when, request.incomplete))

    def _limit_author(http: Request) -> str:
        """Who writes a limit: the athlete in his portal, or the share link it came through
        (``share:<id>``), so the history names the link."""
        link = http.scope.get("vibesynergy_share")
        return f"share:{link.id}" if link is not None else "portal"

    def _limit_saved(saved: dict[str, Any], lang: str, author: str) -> dict[str, Any]:
        followed = limits.follow(rt, saved, author=author, today=today())
        item = limits.get(engine, saved["limit"]["id"], today(), translator(lang))
        # When it would leave too little of the plan (a workout without any exercise, most
        # sessions paused), said in the athlete's language.
        warnings = limits.conflicts(engine, item["reading"], translator(lang))
        return diary_changed({**item, "plan": followed, "warnings": warnings})

    @router.post("/diary/limit")
    def diary_limit_add(request: LimitRequest, http: Request, lang: str = "en") -> dict[str, Any]:
        """A new limit in the athlete's own words (#332); the plan follows at once."""
        author = _limit_author(http)
        saved = limits.add(
            engine,
            request.text or "",
            author=author,
            today=today(),
            injury_id=request.injury_id,
        )
        return _limit_saved(saved, lang, author)

    @router.post("/diary/limit/{limit_id}")
    def diary_limit_change(
        limit_id: str, request: LimitRequest, http: Request, lang: str = "en"
    ) -> dict[str, Any]:
        """Change a limit's wording (``action`` change, ``text``), confirm the sport pauses
        read from it (``action`` confirm: one tap, only then the plan leaves those sessions
        out) or end it (``action`` end, ``reason``: for an advised limit, who cleared it).
        Kept in its history, with who: the athlete, or the share link it came through."""
        author = _limit_author(http)
        if request.action == "confirm":
            saved = limits.change(
                engine, limit_id, author=author, today=today(), confirm_sports=True
            )
        elif request.action == "end":
            saved = limits.end(
                engine, limit_id, author=author, today=today(), reason=request.reason
            )
        elif request.action in (None, "change"):
            saved = limits.change(engine, limit_id, author=author, today=today(), text=request.text)
        else:
            raise ValueError("action is change, confirm or end")
        return _limit_saved(saved, lang, author)

    @router.post("/diary/injury")
    def diary_injury(request: InjuryRequest) -> dict[str, Any]:
        return diary_changed(
            journal.log_injury(
                engine,
                today=today(),
                injury_id=request.injury_id,
                body_part=request.body_part,
                side=request.side,
                kind=request.kind,
                title=request.title,
                when=_date(request.date) if request.date else None,
                pain=request.pain,
                timing=request.timing,
                affects_movement=request.affects_movement,
                note_text=request.note,
                status=request.status,
                notes_text=request.notes,
                pattern={
                    name: value
                    for name in journal.PATTERN_FIELDS
                    if (value := getattr(request, name)) is not None
                }
                or None,
                source_text=request.source_text,
                advice=request.advice,
                score_only=request.score_only,
                sick_until=_date(request.sick_until) if request.sick_until else None,
            )
        )

    @router.post("/diary/injury/entry")
    def diary_injury_entry(request: InjuryEntryRequest) -> dict[str, Any]:
        """Take one log entry back (undo) or comment on it (#461)."""
        when = _date(request.date)
        if request.action == "undo":
            return diary_changed(journal.entry_undo(engine, request.injury_id, when))
        journal.entry_comment(engine, request.injury_id, when, request.text or "")
        return diary_changed({"commented": True})
