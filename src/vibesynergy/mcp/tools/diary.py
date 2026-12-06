"""MCP tools: diary: notes, check-in, injuries (split from mcp/server.py)."""

from __future__ import annotations

from typing import Any

from vibesynergy.core.timeutil import Window
from vibesynergy.mcp.identity import note_source
from vibesynergy.mcp.server import (
    DESTRUCTIVE,
    READ,
    WRITE,
    ToolKit,
    _date,
)
from vibesynergy.query import (
    journal,
    limits,
    sleep_quality,
    views,
)


def register(kit: ToolKit) -> None:
    rt = kit.rt
    engine = kit.engine
    settings = kit.settings
    tool = kit.tool
    today = kit.today
    window = kit.window
    envelope = kit.envelope
    diary_changed = kit.diary_changed

    # Diary: notes, check-in, injuries ---------------------------------------------------

    @tool(READ, "read")
    def vibesynergy_notes(
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
        tag: str | None = None,
    ) -> dict[str, Any]:
        """The user's own diary for a period (default last_28d): notes (with tags such as
        sick, travel, alcohol, stress) and morning check-ins (1-5 scores). Use it to explain
        unusual numbers (an HRV dip during a cold) before drawing conclusions."""
        span = window(period, start, end, "last_28d")
        data = {
            "notes": journal.notes(engine, span, tag),
            "checkins": journal.checkins(engine, span),
            "checkin_scales": journal.CHECKIN_FIELDS,
            "suggested_tags": journal.SUGGESTED_TAGS,
        }
        return envelope(data, span=span)

    @tool(WRITE, "diary.write")
    def vibesynergy_add_note(
        text: str,
        date: str | None = None,
        end: str | None = None,
        tags: list[str] | None = None,
        activity_id: str | None = None,
    ) -> dict[str, Any]:
        """Save a note in the user's diary: for one day (date, default today), a span (date
        to end, e.g. a trip or an illness) or one activity (activity_id). Add tags such as
        sick, travel, alcohol, stress, heat, bad_sleep, race. Only save what the user said
        or confirmed; for pain or an injury use vibesynergy_log_injury instead."""
        start_day = _date(date) if date else today()
        end_day = _date(end) if end else None
        if activity_id:
            activity_id = views.resolve_activity(engine, activity_id)
        saved = journal.add_note(
            engine,
            text=text,
            start=start_day,
            end=end_day,
            tags=tags,
            activity_id=activity_id,
            source=note_source(),
        )
        from vibesynergy.query import icu_notes

        # Opt-in and only when intervals.icu keeps wellness comments private.
        icu_notes.schedule(engine, rt.settings.data_dir, {start_day})
        return diary_changed(saved)

    @tool(DESTRUCTIVE, "diary.write")
    def vibesynergy_edit_note(
        id: str,
        text: str | None = None,
        tags: list[str] | None = None,
        date: str | None = None,
        end: str | None = None,
        delete: bool = False,
    ) -> dict[str, Any]:
        """Change or delete (delete=true) one of the user's notes, by its id from
        vibesynergy_notes. Only when the user asks for it."""
        if delete:
            journal.delete_note(engine, id)
            return diary_changed({"deleted": id})
        return diary_changed(
            journal.edit_note(
                engine,
                id,
                text=text,
                tags=tags,
                start=_date(date) if date else None,
                end=_date(end) if end else None,
            )
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_checkin(
        date: str | None = None,
        sleep_quality: int | None = None,
        soreness: int | None = None,
        mood: int | None = None,
        stress: int | None = None,
        motivation: int | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Save (part of) the user's morning check-in for a day (default today). Scores 1-5:
        sleep_quality, mood and motivation 1 = very poor/low … 5 = very good/high;
        soreness and stress 1 = none … 5 = very high. Fields left out keep their value."""
        when = _date(date) if date else today()
        return diary_changed(
            journal.set_checkin(
                engine,
                when,
                sleep_quality=sleep_quality,
                soreness=soreness,
                mood=mood,
                stress=stress,
                motivation=motivation,
                note=note,
            ),
            span=Window(when, when),
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_sleep_check_set(choice: str, date: str | None = None) -> dict[str, Any]:
        """The user's own verdict on a night's sleep measurement (default: last night, the
        night that ends on `date`). choice: "incomplete" (yes, the measurement is
        incomplete: its sleep and readiness, and whatever else the check found, don't count
        for the advice), "ok" (no, it's right: the automatic sleep check is overruled) or
        "clear" (undo; the automatic check decides again). Only on the user's own word: ask
        first. Garmin's record is never changed. Returns the night's check after the
        choice."""
        when = _date(date) if date else today()
        if when > today():
            raise ValueError("the date is in the future")
        if choice not in ("incomplete", "ok", "clear"):
            raise ValueError('choice must be "incomplete", "ok" or "clear"')
        sleep_quality.set_override(engine, when, None if choice == "clear" else choice)
        mark = sleep_quality.night(engine, getattr(rt, "raw", None), when, settings.timezone)
        return diary_changed(
            {"date": str(when), "sleep_check": sleep_quality.for_context(mark)},
            span=Window(when, when),
        )

    @tool(READ, "read")
    def vibesynergy_injuries(include_resolved: bool = False, days: int = 42) -> dict[str, Any]:
        """The user's injury log: open complaints (and resolved ones with
        include_resolved) with body part, side, status, the pain log of the last `days`
        days and warning flags from fixed rules (pain above 3/10, worse 3 days running, pain
        that changes movement, a returning complaint, no recent update). Relay 'stop'
        flags plainly. Never diagnose: suggest a physiotherapist or doctor for real pain."""
        data = {
            "injuries": journal.injuries(
                engine, today(), include_resolved=include_resolved, days=days
            ),
            # The athlete's limits in force (#332): lasting conditions to train around,
            # next to the complaints. All of them, ended ones too: vibesynergy_limits.
            "limits": limits.for_coach(engine, today()),
            "body_parts": journal.BODY_PARTS,
            "note": journal.NOT_A_DIAGNOSIS,
        }
        warnings = [
            f"{i['title']}: {f['message']}"
            for i in data["injuries"]
            for f in i["flags"]
            if f["level"] in ("stop", "warn")
        ]
        return envelope(data, warnings=warnings)

    @tool(WRITE, "diary.write")
    def vibesynergy_log_injury(
        body_part: str | None = None,
        side: str | None = None,
        injury_id: str | None = None,
        pain: int | None = None,
        timing: str | None = None,
        affects_movement: bool | None = None,
        note: str | None = None,
        kind: str | None = None,
        title: str | None = None,
        status: str | None = None,
        notes: str | None = None,
        date: str | None = None,
        pain_rest: int | None = None,
        pain_movement: int | None = None,
        pain_exercise: int | None = None,
        pain_exercise_sport: str | None = None,
        pain_after: int | None = None,
        pain_night: bool | None = None,
        frequency: str | None = None,
        duration: str | None = None,
        character: list[str] | None = None,
        provoking: list[str] | None = None,
        course: str | None = None,
        pain_night_kind: str | None = None,
        functional: list[str] | None = None,
        onset_precision: str | None = None,
        assessed_by: str | None = None,
        assessed_on: str | None = None,
        assessed_verdict: str | None = None,
        assessed_advice: str | None = None,
        period_start: str | None = None,
        period_precision: str | None = None,
        period_end: str | None = None,
        period_pain_low: int | None = None,
        period_pain_high: int | None = None,
        period_note: str | None = None,
    ) -> dict[str, Any]:
        """Log pain or an injury the way the user says it ("left calf tight after the run,
        3/10"). Identify it by injury_id, or by body_part + side (left, right, both, none):
        the open injury there is used, or a new one starts. pain 0-10 is that day's worst
        (maximum) pain; timing (optional): during, after, morning or rest. affects_movement
        if it changes how they move. status: active, improving, resolved. notes: diagnosis,
        physio advice or return-to-run steps (appended). kind: niggle, pain or injury.

        The pattern, all optional; leave out what the user did not say (unknown is never
        0, and unknown keeps the strict safety rules): pain_rest, pain_movement (during the
        movements in provoking), pain_exercise (with pain_exercise_sport), pain_after
        (after exercise), each 0-10; pain_night true/false; frequency: intermittent,
        frequent or continuous; duration: seconds, minutes, hours or persistent;
        character: any of sharp, dull, burning, radiating, electric; provoking: the
        movements or activities that bring it on (free text); course: better, stable or
        worse. With a pattern, pain may be left out (the highest score is the maximum) and
        timing follows from it. Only high pain that is explicitly intermittent, short
        (seconds or minutes), with pain_movement high, pain_rest known and lower and
        pain_night false, rests
        just the sports that load the region (from the knowledge base) instead of the whole
        day. pain_night_kind (with pain_night): positional (only when lying on it, eases
        when changing position: may still be scoped), wakes (wakes them whatever the
        position) or constant. functional: what it limits in daily life (free text, e.g.
        "stairs").

        A professional's assessment, only when the user says one was made: assessed_by
        (physiotherapist or doctor), assessed_on (date, default today), assessed_verdict
        (train: keep training; avoid: keep training, avoid the movements named; rest) and
        assessed_advice (their advice in the user's words). train or avoid lets radiating
        or night pain be scoped instead of resting the whole day; red flags still win.

        Retrospective entry ("it has been 3 to 6 since about October"): period_start
        (YYYY-MM-DD, or YYYY-MM for about that month; period_precision day, week or month),
        period_end (empty while it goes on), period_pain_high (needed) and period_pain_low.
        Never invent exact dates or daily scores. A new complaint started this way takes
        the period's start as its onset; onset_precision says how exact an onset is.
        Ask for side and pain when missing. Returns the injury with its warning flags;
        relay them. Never diagnose."""
        pattern = {
            "pain_rest": pain_rest,
            "pain_movement": pain_movement,
            "pain_exercise": pain_exercise,
            "pain_exercise_sport": pain_exercise_sport,
            "pain_after": pain_after,
            "pain_night": pain_night,
            "frequency": frequency,
            "duration": duration,
            "character": character,
            "provoking": provoking,
            "course": course,
            "pain_night_kind": pain_night_kind,
            "functional": functional,
        }
        extras = journal.injury_extras(
            {
                "onset_precision": onset_precision,
                "assessed_by": assessed_by,
                "assessed_on": assessed_on,
                "assessed_verdict": assessed_verdict,
                "assessed_advice": assessed_advice,
                "period_start": period_start,
                "period_precision": period_precision,
                "period_end": period_end,
                "period_pain_low": period_pain_low,
                "period_pain_high": period_pain_high,
                "period_note": period_note,
            }
        )
        # The verdict loosens the injury rules (#328): through the same gate as
        # vibesynergy_injury_assessment; an advisory AI coach's verdict becomes a proposal,
        # the rest of the entry is saved.
        assessment = extras.pop("assessment", None)
        out = journal.log_injury(
            engine,
            today=today(),
            injury_id=injury_id,
            body_part=body_part,
            side=side,
            kind=kind,
            title=title,
            when=_date(date) if date else None,
            pain=pain,
            timing=timing,
            affects_movement=affects_movement,
            note_text=note,
            status=status,
            notes_text=notes,
            pattern={k: v for k, v in pattern.items() if v is not None} or None,
            **extras,
        )
        if assessment is not None:
            held = _assessment_gate({"injury_id": out["id"], **assessment})
            if held is not None:
                out = {**out, "assessment_proposal": held}
            else:
                out = journal.log_injury(
                    engine, today=today(), injury_id=out["id"], assessment=assessment
                )
        warnings = [f["message"] for f in out["flags"] if f["level"] in ("stop", "warn")]
        return diary_changed(out, warnings=warnings)

    def _assessment_gate(arguments: dict[str, Any]) -> dict[str, Any] | None:
        """``None`` when this connection may record the verdict now (own agent, primary AI
        coach), else the stored proposal (advisory AI coach)."""
        from vibesynergy.mcp.identity import current_author, current_label
        from vibesynergy.query import plan_proposals

        return plan_proposals.gate(
            engine,
            journal.ASSESSMENT_TOOL,
            arguments,
            reason="A professional's assessment of a complaint",
            approval_id=None,
            author=current_author() or "mcp",
            author_name=current_label(),
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_injury_assessment(
        injury_id: str,
        assessed_verdict: str,
        assessed_by: str | None = None,
        assessed_on: str | None = None,
        assessed_advice: str | None = None,
    ) -> dict[str, Any]:
        """Record, change or end a professional's assessment of a complaint, only when the
        user says one was made. assessed_verdict: train (keep training), avoid (keep
        training, avoid the movements named), rest (the whole day rests at any pain score
        until the verdict is changed or ended) or none (end the assessment).
        assessed_by: physiotherapist or doctor; assessed_on: date (default today);
        assessed_advice: their advice in the user's words. A train/avoid verdict only covers
        the complaint as it was up to its date: a later, worse entry is judged without it.
        It loosens the injury rules, so the athlete's own agent and the primary AI coach
        record it at once; from an advisory AI coach it becomes a proposal the athlete
        approves (Waiting for you). Red flags always win."""
        extras = journal.injury_extras(
            {
                "assessed_by": assessed_by,
                "assessed_on": assessed_on,
                "assessed_verdict": assessed_verdict,
                "assessed_advice": assessed_advice,
            }
        )
        arguments = {"injury_id": injury_id, **(extras.get("assessment") or {})}
        held = _assessment_gate(arguments)
        if held is not None:
            return envelope(held)
        out = journal.log_injury(
            engine, today=today(), injury_id=injury_id, assessment=extras.get("assessment")
        )
        warnings = [f["message"] for f in out["flags"] if f["level"] in ("stop", "warn")]
        return diary_changed(out, warnings=warnings)

    # Limits (#332): lasting conditions to train around, next to the complaints -----------
    # The writes (add, change, end) are plan tools: mcp/tools/orientation.py.

    @tool(READ, "read")
    def vibesynergy_limits(include_ended: bool = True) -> dict[str, Any]:
        """The athlete's limits (Health → Complaints → Limits): lasting conditions he trains
        around ("no jumping while the knee is sore", "no overhead pressing for now"), unlike
        a complaint, which starts, is followed and ends. Per limit: text (his own words, the
        source), reading (what VibeSynergy understood: sports paused, suggested_sports (a
        pause read from his words that waits for his confirmation and does nothing yet),
        exercises with code or label_contains, action exclude, adjust (take care: his words
        go on that exercise's step) or allow, and said (his instruction), until, review_on,
        kind advised or preference, note), read_by (parser or ai), understood (the reading
        in words), status (active or ended, never deleted), past_until and review_due, and
        history (old and new text and reading, author, when, the plan revision it caused).
        A limit narrows what a method offers; it never loosens a safety rule."""
        return envelope({"limits": limits.listing(engine, today(), include_ended=include_ended)})

    @tool(WRITE, "coach.write")
    def vibesynergy_limit_from_memory(item_id: str, apply: bool = False) -> dict[str, Any]:
        """Move one item of the AI coach's memory (vibesynergy_coach_state: the context's
        constraints, by id) that is really a physical limit into Limits, its text word for
        word, and retire the memory item (it stays in the memory's history with its undo).
        One source for the restriction from then on. apply=false (the default) only shows
        what it would do and how the text reads; apply=true carries it out, and the plan
        follows like any new limit. Safe to call again when a move was interrupted. The
        athlete's own agent and the primary AI coach; the history names who moved it."""
        moved = limits.from_memory(
            engine, item_id, author=note_source(), today=today(), apply=apply
        )
        if not moved.get("applied"):
            return envelope(moved)
        followed = limits.follow(rt, moved, author=note_source(), today=today())
        return diary_changed({**moved, "plan": followed})
