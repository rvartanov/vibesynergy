"""MCP tools: diary: notes, check-in, injuries (split from mcp/server.py)."""

from __future__ import annotations

from typing import Any

from vibesynergy.core.timeutil import Window
from vibesynergy.mcp.identity import current_author, current_label, current_scopes, note_source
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
        day. Ask for side and pain when missing. Returns the injury with its warning flags;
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
        }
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
        )
        warnings = [f["message"] for f in out["flags"] if f["level"] in ("stop", "warn")]
        return diary_changed(out, warnings=warnings)

    # Limits (#332): lasting conditions to train around, next to the complaints -----------
    # A limit changes the plan, so it follows the plan's rules (plan_proposals.gate): the
    # athlete's own agent writes at once; an AI coach's change is a proposal under Waiting
    # for you (the primary AI coach's with approval_id at once). The one exception: the
    # primary AI coach may narrow its reading at once (a false positive dropped).

    def _limit_write(
        tool_name: str,
        arguments: dict[str, Any],
        *,
        reason: str | None,
        approval_id: str | None,
        narrowing: bool = False,
    ) -> dict[str, Any]:
        from mcp.server.mcpserver.exceptions import ToolError

        from vibesynergy.mcp import roles
        from vibesynergy.mcp.scopes import scope_denied
        from vibesynergy.query import plan_proposals

        arguments = {k: v for k, v in arguments.items() if v is not None and v is not False}
        role = roles.current(engine)
        if not (role == roles.PRIMARY and narrowing and not approval_id):
            held = plan_proposals.gate(
                engine,
                tool_name,
                arguments,
                reason=(reason or "").strip() or "the athlete's limit",
                approval_id=approval_id,
                author=current_author() or note_source() or "mcp",
                author_name=current_label(),
            )
            if held is not None:
                return envelope(held)
        if "diary.write" not in current_scopes():
            raise ToolError(scope_denied("diary.write"))
        out = limits.execute(
            rt, tool_name, arguments, author=note_source(), today=today(), reason=reason or ""
        )
        warnings = out.pop("warnings", [])
        return diary_changed(out, warnings=warnings) if warnings else diary_changed(out)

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

    @tool(WRITE, "diary.write")
    def vibesynergy_limit_add(
        text: str,
        injury_id: str | None = None,
        confirm_sports: bool = False,
        reason: str | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Add a limit in the athlete's own words, as one text: a request or a question
        ("no overhead pressing for now, my shoulder needs rest"; "no runs until 15 March,
        my physio's advice"). Only what he said. injury_id: the complaint it came from.
        VibeSynergy reads the text (understood). A sport pause it reads is only a suggestion
        until he confirms it: confirm_sports=true when he explicitly asked to pause that
        sport. A limit changes the plan, so it follows the plan's rules: the athlete's own
        agent writes it at once and the plan follows as one revision with undo; an AI
        coach's limit is stored as a proposal he approves under Waiting for you (status
        waiting), the primary AI coach's at once with approval_id ('proposal:<id>' or
        'reply:<id>'). Never through a chat agreement. warnings say when it would leave too
        little of the plan."""
        return _limit_write(
            "vibesynergy_limit_add",
            {"text": text, "injury_id": injury_id, "confirm_sports": confirm_sports},
            reason=reason,
            approval_id=approval_id,
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_limit_change(
        limit_id: str,
        text: str | None = None,
        reading: dict[str, Any] | None = None,
        confirm_sports: bool = False,
        reason: str | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Change a limit: text is a new wording by the athlete (read again), reading is
        your corrected reading of his words, confirm_sports confirms the sport pauses
        suggested from them. reading: {"sports": [run, ride, swim, strength, mobility,
        core] it pauses, "suggested_sports": [...], "exercises": [{"code": a Garmin exercise
        code or category such as PLYO, SQUAT or LUNGE/WALKING_LUNGE, or "label_contains":
        words in the method's exercise label, "label", "action": "exclude", "adjust" or
        "allow", "said": his words for it}], "until": YYYY-MM-DD or null, "review_on",
        "kind": "advised", "preference" or null, "temporary", "note"}. Per limit the most
        specific rule wins per exercise ("SQUAT exclude" with "SQUAT/GOBLET_SQUAT allow"
        keeps the goblet squat). The text stays the source. Rights: the athlete's own agent
        changes at once. The primary AI coach may NARROW the reading at once (fewer or
        narrower sports and exercises, a milder action, an earlier end: a false positive
        dropped); anything wider, a new text, a confirmation and every change by an advisory
        AI coach is a proposal the athlete approves (status waiting), unless the primary
        gives approval_id. The plan follows as one revision with undo."""
        current = limits.get(engine, limit_id, today())
        narrowing = (
            reading is not None
            and text is None
            and not confirm_sports
            and limits.narrows(current["reading"], limits.check_reading(reading))
        )
        return _limit_write(
            "vibesynergy_limit_change",
            {
                "limit_id": limit_id,
                "text": text,
                "reading": reading,
                "confirm_sports": confirm_sports,
            },
            reason=reason,
            approval_id=approval_id,
            narrowing=narrowing,
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_limit_end(
        limit_id: str, reason: str | None = None, approval_id: str | None = None
    ) -> dict[str, Any]:
        """End a limit on the athlete's word. It stays in the history as ended, never
        deleted. An advised limit ended before its date needs reason: who cleared it, or
        that it is his own decision. Rights as for vibesynergy_limit_add: an AI coach's end
        is a proposal the athlete approves (the primary's at once with approval_id). The
        plan follows: the season is built again as the method has it; past sessions never
        change. There is no separate return ramp: the revision's cause reaches the replan
        run of the AI coach, which eases a paused sport back in."""
        return _limit_write(
            "vibesynergy_limit_end",
            {"limit_id": limit_id, "reason": reason},
            reason=reason,
            approval_id=approval_id,
        )

    @tool(WRITE, "coach.write")
    def vibesynergy_limit_from_memory(
        item_id: str, apply: bool = False, approval_id: str | None = None
    ) -> dict[str, Any]:
        """Move one item of the AI coach's memory (vibesynergy_coach_state: the context's
        constraints, by id) that is really a physical limit into Limits, its text word for
        word, and retire the memory item (it stays in the memory's history with its undo).
        One source for the restriction from then on. apply=false (the default) only shows
        what it would do and how the text reads; apply=true carries it out, and the plan
        follows like any new limit. Safe to call again when a move was interrupted. The
        athlete's own agent only, or the primary AI coach with approval_id."""
        from vibesynergy.query import plan_proposals

        if apply:
            plan_proposals.require_approval(engine, "vibesynergy_limit_from_memory", approval_id)
        moved = limits.from_memory(
            engine, item_id, author=note_source(), today=today(), apply=apply
        )
        if not moved.get("applied"):
            return envelope(moved)
        followed = limits.follow(rt, moved, author=note_source(), today=today())
        return diary_changed({**moved, "plan": followed})
