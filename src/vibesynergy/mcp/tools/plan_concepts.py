"""MCP tools: concept plans (#382, step 2).

A concept is a staged plan for a date range: the AI session opens one with the athlete's
request, writes weeks and sessions into it, checks it, shows the athlete the preview, and
submits it as one plan revision (log entry, notice, undo, comments) or keeps it as a concept.
A concept changes nothing in the plan, the calendar or a device until it is submitted.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError

from vibesynergy.mcp.identity import current_author, current_label, current_scopes
from vibesynergy.mcp.server import ICU_WRITE, READ, WRITE, ToolKit
from vibesynergy.query import plan_changes, plan_concepts, plan_model


def register(kit: ToolKit) -> None:
    rt = kit.rt
    engine = kit.engine
    tool = kit.tool
    today = kit.today
    envelope = kit.envelope

    def _horizon_end():
        from vibesynergy.query import horizon

        return horizon.window(rt.settings.data_dir, today())[1]

    def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except plan_model.PlanMoved:
            raise  # the caller says that the plan changed in the meantime
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    def _who() -> dict[str, Any]:
        """Who changes a concept: its author, or the athlete's own agent (any concept)."""
        from vibesynergy.mcp import roles

        return {"author": current_author() or "mcp", "own": roles.current(engine) == roles.OWN}

    @tool(WRITE, "plan.write")
    def vibesynergy_plan_concept_open(
        start: str,
        end: str,
        request: str | None = None,
        request_ref: str | None = None,
        choices: dict[str, Any] | None = None,
        start_from: Literal["stored", "empty"] = "stored",
        title: str | None = None,
    ) -> dict[str, Any]:
        """Open a concept plan for start..end (days after today): a workspace to build or
        reshape that part of the plan without touching the plan, the calendar or a device.
        Use it when the athlete asks for a plan or a larger change: write the concept with
        vibesynergy_plan_concept_write, check it with vibesynergy_plan_concept_check, go
        round again until it meets the request, then show the preview
        (vibesynergy_plan_concept) and submit it (vibesynergy_plan_concept_submit) or keep it.

        request: what was asked, in the athlete's own words. request_ref: the athlete's own
        message it rests on: comment:<id> (his comment on a change), reply:<id> (his reply
        in the coach feed) or chat:<id> (his message in the chat); it must exist and be his,
        and its text is the request when request is empty. choices: the preset choices of the
        request as given (sport, goal, days, anything). start_from: "stored" (default)
        starts from the stored plan of the range, so only what you write changes; "empty"
        starts blank: on submit every planned session of the range after today that you do
        not write is taken out, every week of the range that has not started keeps only the
        fields you write (phase, kind, hours and note you do not write are cleared), and
        every target of those weeks you do not write is taken out. With either, agreements,
        the athlete's own sessions and what was added to the plan after you opened the
        concept stay (the preview lists the latter under changed_since_open). Without a plan
        yet the concept makes the first one when it is submitted. Only you (and the
        athlete's own agent) write into, submit or discard the concept. Returns the concept
        with its id."""
        found = _call(
            plan_concepts.open_concept,
            engine,
            start=start,
            end=end,
            author=current_author() or "mcp",
            today=today(),
            title=title or "",
            request=request,
            request_ref=request_ref,
            choices=choices,
            base=start_from,
        )
        found.pop("items", None)
        return envelope({"concept": found})

    @tool(WRITE, "plan.write")
    def vibesynergy_plan_concept_write(
        concept_id: int,
        sessions: list[dict[str, Any]] | None = None,
        weeks: list[dict[str, Any]] | None = None,
        targets: list[dict[str, Any]] | None = None,
        drop: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Write weeks, targets and sessions into an open concept; nothing in the plan
        changes. Call it as often as you like: a week's fields add to what the concept has
        for that week, a target or session replaces the concept's one with the same week
        and sport or session id. A new session gets its session_id in the answer (under
        weeks), so you can change or remove it later. Every item lies in the concept's
        range and is checked as a plan write is (steps understood, complete on its own,
        not on or before today); coaching is not checked here: use
        vibesynergy_plan_concept_check.

        The same shapes as vibesynergy_revision_tune. sessions: {"session_id"?, "date",
        "name"?, "sport"?, "description"?, "template_id"?, "template_params"?, "slot"?} to
        add or change one (description is intervals.icu step text, cue first, every step
        named; or template_id from vibesynergy_workout_library builds the text from the
        workout method), or {"session_id", "remove": true} to take one out. weeks:
        {"monday", "note"?, "phase"?, "kind"?, "hours"?} (only what you give changes).
        targets: {"monday", "sport", "time_s"?, "distance_m"?, "load"?} (no values removes
        it). drop: forget the concept's own change, so the stored plan stays as it is
        there: {"session_id"} (a session the concept adds, changes or takes out),
        {"monday"} (its fields for that week) or {"monday", "sport"} (its target). That is
        not the same as {"session_id", "remove": true}, which takes a stored session out of
        the plan. Only the concept's author or the athlete's own agent writes into it.
        Returns the concept and the revision it would be so far: per week what is added,
        changed, moved or taken out (with session ids), the counts, and left_out (items
        that moved into the past since they were written: they are left out, not
        refused)."""
        return envelope(
            _call(
                plan_concepts.write,
                engine,
                concept_id,
                today=today(),
                horizon_end=_horizon_end(),
                sessions=sessions,
                weeks=weeks,
                targets=targets,
                drop=drop,
                language=plan_changes.plan_language(rt.settings.data_dir),
                data_dir=rt.settings.data_dir,
                **_who(),
            )
        )

    @tool(READ, "read")
    def vibesynergy_plan_concept(
        concept_id: int | None = None,
        status: Literal["open", "submitted", "discarded", "all"] = "open",
        full: bool = False,
    ) -> dict[str, Any]:
        """Without concept_id: the concept plans (default the open ones), newest first,
        with their range, request and counts. With concept_id: the preview of one, as the
        athlete would see it before he applies it: the concept (request, choices, what was
        written), weeks (per week what is added, changed, moved or taken out against the
        stored plan), counts, flags (what the revision's entry would say), ownership (the
        changes that touch an agreement or the athlete's own session: they become proposals
        unless the athlete himself submits), changed_since_open (what changed in the stored
        plan of the range after the concept was opened, and what the submit does with it:
        overwritten, removed, or kept when it was added later and the concept starts empty;
        to tell the athlete, nothing blocks), left_out (items that moved into the past:
        left out of the submit), first_plan (true when the submit makes the first plan) and
        plan (the range as it would be: per week phase, kind, hours, note and sessions).
        full=true adds every change with its state before and after."""
        if concept_id is None:
            return envelope(
                {
                    "concepts": _call(
                        plan_concepts.listing, engine, None if status == "all" else status
                    )
                }
            )
        return envelope(
            _call(
                plan_concepts.preview,
                engine,
                concept_id,
                today=today(),
                horizon_end=_horizon_end(),
                full=full,
            )
        )

    @tool(READ, "read")
    def vibesynergy_plan_concept_check(concept_id: int) -> dict[str, Any]:
        """Check an open concept: the plan checks (the same as vibesynergy_plan_check) run
        on the plan as it would be once the concept is applied, in the concept's weeks and
        season-wide. Findings inform you; none blocks, refuses or changes anything. Weigh
        them with the request and the athlete, change the concept where it falls short and
        check again; what cannot be met you say plainly with the reason. Per finding: id,
        where, found (en and nl), check, severity ("likely a problem" or "worth a look") and
        rests_on (the knowledge-base rule or the athlete's setting). not_checked lists what
        did not run and why; left_out the items that moved into the past (not checked, not
        submitted).

        Each finding also has a key, a status (open, accepted, asked) and its reason, from
        what you marked with vibesynergy_plan_concept_mark. fixed counts findings you marked
        fixed that are gone. verdict says what the concept's card leads with: ready (nothing
        open), choices (n questions for the athlete), working (a finding is still open) or,
        once shown, needs_look. Fix what you can and check again until nothing fixable is
        left or a round changes nothing; mark the rest and ask the athlete only real
        conflicts or important choices."""
        return envelope(
            _call(
                plan_concepts.check,
                engine,
                rt.settings.data_dir,
                concept_id,
                today=today(),
                horizon_end=_horizon_end(),
            )
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_plan_concept_mark(
        concept_id: int, marks: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Record what you did with findings of vibesynergy_plan_concept_check, so the
        concept's card can lead with a verdict instead of a list. marks: {"key", "status",
        "reason"?, "question"?} per finding (key from the check). status: "fixed" (you
        changed the concept; a finding that still shows stays open), "accepted" (it stands:
        a one-line reason is required, the athlete only sees it under Details) or "asked"
        (a real conflict or important choice you put to the athlete as a question; give the
        same question text to findings one question settles). At most 3 questions at once.
        Marking changes nothing in the plan or the concept's items. Returns the check as it
        stands, with the verdict. Only the concept's author or the athlete's own agent marks."""
        return envelope(
            _call(
                plan_concepts.mark,
                engine,
                rt.settings.data_dir,
                concept_id,
                marks,
                today=today(),
                horizon_end=_horizon_end(),
                **_who(),
            )
        )

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_concept_submit(
        concept_id: int,
        reason: str,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
    ) -> dict[str, Any]:
        """Apply an open concept as one plan revision, the way every revision applies: one
        plan version, one entry in the change log with per week before and after, a notice,
        undo for the whole revision (vibesynergy_plan_revision_revert) and room for the
        athlete's comment; intervals.icu and Garmin get it as for any revision. reason: why,
        in a sentence or two for the athlete; it is the entry's text. Items that moved into
        the past are left out (left_out); what changed in the plan since the concept was
        opened is listed (changed_since_open). Without a plan this makes the first one.

        Who applies it at once: the athlete's own agent; the primary AI coach with
        approval_id (his approval, taken only when the revision is applied); VibeSynergy's
        own AI coach when the concept's request_ref is a comment or reply the athlete
        wrote in the last 48 hours that no earlier submit used (one message, one
        submit); an app set as primary AI coach when the athlete switched on "May apply
        plan changes I agreed to in the chat" for it, with athlete_confirmed=true and
        confirmation (his own words of yes). A concept made for "make my plan" in the chat
        (request_ref the chat message that started it) only the athlete applies. Otherwise
        nothing changes and it stays a concept for the athlete to apply himself (status
        concept); an advisory AI coach's concept always does. Only the concept's author or
        the athlete's own agent submits it. Changes to an agreement or to a session the
        athlete made himself are left out of the revision unless he submits himself: each
        becomes a proposal he approves under Waiting for you (proposals). The AI coach with
        full AI mode for the whole plan may submit its own concept for the weeks beyond the
        plan horizon without asking; held_because says why one stays a concept. While a revision
        is running nothing is submitted (status waiting): submit again when it ends."""
        from vibesynergy.coach_runner import replan
        from vibesynergy.mcp import identity, roles
        from vibesynergy.query import chat as chat_q
        from vibesynergy.query import chat_approval, full_ai_changes, plan_proposals

        role = roles.current(engine)
        author = current_author() or "mcp"
        client = identity.current_connection().client
        mode = full_ai_changes.holds(rt)
        full_ai = mode is not None
        found = _call(plan_concepts.get, engine, concept_id)
        if found["status"] != plan_concepts.OPEN:
            raise ToolError(f"concept {concept_id} is {found['status']}: nothing to submit")
        if role != roles.OWN and found["author"] != author:
            raise ToolError(
                f"concept {concept_id} was opened by another AI session: only that session or "
                "the athlete's own agent submits it."
            )
        approval = None
        audit = None
        request_ref = None
        why = "own"
        if role == roles.OWN:
            pass
        elif chat_q.function_request(engine, found.get("request_ref")):
            # Made for a function of the chat with the AI coach (#382, "make my plan"): only
            # the athlete applies it, with the card's button or as his own agent; never a
            # run of the AI coach.
            why = "chat_concept"
        elif role == roles.PRIMARY and (approval_id or "").strip():
            checked = _call(
                plan_proposals.check_approval, engine, approval_id or "", author=author, take=False
            )
            approval, why = checked["reference"], "approval"
        elif (
            role == roles.PRIMARY
            and client == roles.RUNNER_CLIENT
            and not full_ai  # a message of his is no yes to a whole concept
            and plan_concepts.request_usable(engine, found.get("request_ref")) is None
        ):
            why, request_ref = "request", found["request_ref"]
            audit = {
                "action": "plan.concept.apply",
                "client_id": client,
                "detail": {"concept": int(concept_id), "request_ref": found["request_ref"]},
            }
        elif (
            role == roles.PRIMARY
            and client != roles.RUNNER_CLIENT
            and not full_ai  # nobody sits next to it, so the words it passes along are no yes
            and athlete_confirmed
            and chat_approval.enabled(engine, client)
        ):
            try:
                words = chat_approval.clean_confirmation(confirmation)
            except chat_approval.ChatError as exc:
                raise ToolError(str(exc)) from exc
            if plan_proposals.is_yes(words):
                why = "chat"
                audit = {
                    "action": "plan.chat_change.apply",
                    "client_id": client,
                    "detail": {"concept": int(concept_id), "confirmation": words},
                }
            else:
                why = "not_yes"
        elif mode is not None and "plan.write" in current_scopes():
            return _full_ai_submit(mode, concept_id, reason, author, client)
        else:
            why = "none"
        if why not in ("own", "approval", "request", "chat"):
            return envelope(
                {
                    "status": "concept",
                    "written": False,
                    "concept_id": int(concept_id),
                    "note": "Kept as a concept: nothing changed in the plan. "
                    + _held_note(role, why),
                }
            )
        running = replan.running(rt)
        if running is not None:
            return envelope(
                {
                    "status": "waiting",
                    "written": False,
                    "concept_id": int(concept_id),
                    "revision_progress": running,
                    "summary": replan.summary(running),
                    "note": "A plan revision is running: submit again when it ends.",
                }
            )
        from vibesynergy.coach_runner import replan

        watch = replan.watch_notes(rt)
        out = _call(
            plan_concepts.submit,
            engine,
            concept_id,
            reason=reason,
            author=author,
            today=today(),
            horizon_end=_horizon_end(),
            own=role == roles.OWN,
            approval=approval,
            audit=audit,
            request_ref=request_ref,
            language=plan_changes.plan_language(rt.settings.data_dir),
            data_dir=rt.settings.data_dir,
        )
        if watch is not None and out.get("revision"):
            watch.finish(out["revision"], large=True)  # a week's note that no longer fits (#788)
            watch.merge_into(out)
        proposals: list[dict[str, Any]] = []
        for name, arguments in out.pop("held_calls"):
            try:
                made = plan_proposals.propose(
                    engine,
                    tool=name,
                    arguments=arguments,
                    reason=reason,
                    author=author,
                    author_name=current_label(),
                    role=role,
                )
                proposals.append(
                    {
                        "proposal_id": made["id"],
                        "tool": name,
                        "link": plan_proposals.proposal_link(made["id"]),
                    }
                )
            except ValueError as exc:  # it can no longer be carried out: said, not stored
                proposals.append({"tool": name, "arguments": arguments, "error": str(exc)})
        if proposals:
            plan_concepts.record_proposals(engine, concept_id, proposals)
        if out.get("revision"):
            plan_model.mirror_soon(rt.jobs)
        return envelope(
            {
                **out,
                "status": "applied" if out.get("revision") else "nothing_changed",
                "written": bool(out.get("revision")),
                "concept_id": int(concept_id),
                "proposals": proposals,
                "note": (
                    "Applied as one plan revision with an entry, a notice and undo "
                    "(vibesynergy_plan_revision_revert); the athlete can comment on it. "
                    if out.get("revision")
                    else "The concept changed nothing in the plan. "
                )
                + (
                    "Changes to agreements or the athlete's own sessions are proposals he "
                    "approves under Waiting for you."
                    if proposals
                    else ""
                ),
            }
        )

    def _full_ai_submit(
        mode: dict[str, Any], concept_id: int, reason: str, author: str, client: str
    ) -> dict[str, Any]:
        """The holder of full AI mode applies its own concept for the weeks beyond the plan
        horizon (#844) when its level and the checks allow it; else it stays a concept."""
        from vibesynergy.coach_runner import replan
        from vibesynergy.coach_runner import settings as runner_settings
        from vibesynergy.query import full_ai_changes, full_ai_season

        out: dict[str, Any] = {}
        if replan.running(rt) is not None:
            why = ["revision"]
        else:
            with runner_settings.store(rt).lock("full_ai_change"):
                # Asked again now: he may have switched it off while this waited its turn.
                level = (full_ai_changes.holds(rt) or {}).get("level", "")
                seen = plan_model.version_now(engine, plan_model.current_plan_id(engine))
                shown = plan_concepts.version(_call(plan_concepts.get, engine, concept_id))
                why = full_ai_season.blockers(
                    rt,
                    level,
                    concept_id,
                    today=today(),
                    horizon=(today(), _horizon_end()),
                )
                if not why:
                    watch = replan.watch_notes(rt)
                    try:
                        with plan_model.checked_at(seen):
                            out = _call(
                                plan_concepts.submit,
                                engine,
                                concept_id,
                                reason=reason,
                                author=author,
                                today=today(),
                                horizon_end=_horizon_end(),
                                own=False,
                                expected=shown,
                                full_ai=True,
                                audit={
                                    "action": "plan.full_ai_change.apply",
                                    "client_id": client,
                                    "detail": {"concept": int(concept_id)},
                                },
                                language=plan_changes.plan_language(rt.settings.data_dir),
                                data_dir=rt.settings.data_dir,
                            )
                    except plan_model.PlanMoved:
                        why = ["moved"]
                    if watch is not None and out.get("revision"):
                        watch.finish(out["revision"], large=True)
                        watch.merge_into(out)
        if why:
            return envelope(
                {
                    "status": "concept",
                    "written": False,
                    "concept_id": int(concept_id),
                    "held_because": why,
                    "note": "Kept as a concept: nothing changed in the plan. "
                    + full_ai_season.held_text(why)
                    + ". Tell the athlete why you suggest it; he applies it himself.",
                }
            )
        out.pop("held_calls", None)
        out.pop("held_changes", None)
        if out.get("revision"):
            plan_model.mirror_soon(rt.jobs)
        return envelope(
            {
                **out,
                "status": "applied" if out.get("revision") else "nothing_changed",
                "written": bool(out.get("revision")),
                "concept_id": int(concept_id),
                "note": "Applied by you in full AI mode as one plan revision with one Undo. Send "
                "one vibesynergy_chat_start message (kind change, revision: this number) that "
                "names the cause, the weeks that change, what it means for the goal and any "
                "finding you accepted."
                if out.get("revision")
                else "The concept changed nothing in the plan.",
            }
        )

    @tool(WRITE, "plan.write")
    def vibesynergy_plan_concept_discard(concept_id: int) -> dict[str, Any]:
        """Set an open concept aside when the athlete does not want it (or a newer one
        replaces it). It stays listed as discarded and changed nothing in the plan. To keep
        a concept for later, do nothing: it stays open. Only the concept's author or the
        athlete's own agent discards it."""
        return envelope({"concept": _call(plan_concepts.discard, engine, concept_id, **_who())})

    def _held_note(role: str, why: str) -> str:
        from vibesynergy.mcp import roles

        if role == roles.ADVISORY:
            return "An advisory AI coach's concept is applied by the athlete."
        if why == "not_yes":
            return "The confirmation does not read as an explicit yes from the athlete."
        if why == "chat_concept":
            return (
                "This concept was made in the chat: the athlete applies it himself with "
                "Doorvoeren under its preview."
            )
        return (
            "It applies at once with the athlete's approval_id, for VibeSynergy's own AI "
            "coach when request_ref is his recent comment or reply not used before, or for "
            "an app he allowed to apply what he agreed to in the chat (athlete_confirmed "
            "and confirmation); else he applies it himself."
        )
