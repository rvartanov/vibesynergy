"""MCP tools: concept plans (#382, step 2).

A concept is a staged plan for a date range: the AI session opens one with the athlete's
request, writes weeks and sessions into it, checks it, shows the athlete the preview, and
submits it as one plan revision (log entry, notice, undo, comments) or keeps it as a concept.
A concept changes nothing in the plan, the calendar or a device until it is submitted.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError

from vibesynergy.mcp.identity import current_author, current_label
from vibesynergy.mcp.server import ICU_WRITE, READ, WRITE, ToolKit
from vibesynergy.query import plan_concepts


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
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @tool(WRITE, "plan.write")
    def vibesynergy_plan_concept_open(
        start: str,
        end: str,
        request: str | None = None,
        requested_by_athlete: bool = False,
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

        request: what was asked, in the athlete's own words (or comment:<id> of his
        comment); requested_by_athlete=true when he asked for it himself. choices: the
        preset choices of the request as given (sport, goal, days, anything). start_from:
        "stored" (default) starts from the stored plan of the range, so only what you write
        changes; "empty" starts blank, so every stored session of the range you do not
        write again is taken out on submit (agreements and the athlete's own sessions stay).
        Returns the concept with its id."""
        found = _call(
            plan_concepts.open_concept,
            engine,
            start=start,
            end=end,
            author=current_author() or "mcp",
            today=today(),
            title=title or "",
            request=request,
            requested_by_athlete=requested_by_athlete,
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
        it). Returns the concept and the revision it would be so far: per week what is
        added, changed, moved or taken out (with session ids), and the counts."""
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
        unless the athlete himself submits) and plan (the range as it would be: per week
        phase, kind, hours, note and sessions). full=true adds every change with its state
        before and after."""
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
        did not run and why."""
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

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_concept_submit(
        concept_id: int, reason: str, approval_id: str | None = None
    ) -> dict[str, Any]:
        """Apply an open concept as one plan revision, the way every revision applies: one
        plan version, one entry in the change log with per week before and after, a notice,
        undo for the whole revision (vibesynergy_plan_revision_revert) and room for the
        athlete's comment; intervals.icu and Garmin get it as for any revision. reason: why,
        in a sentence or two for the athlete; it is the entry's text.

        Who applies it: the athlete's own agent at once; the primary AI coach at once when
        the concept carries the athlete's own request (requested_by_athlete when it was
        opened) or with approval_id (his approval); otherwise nothing changes and it stays a
        concept for the athlete to apply himself (status concept). An advisory AI coach's
        concept always stays a concept. Changes to an agreement or to a session the athlete
        made himself are left out of the revision unless he submits himself: each becomes a
        proposal he approves under Waiting for you (proposals). While a revision is running
        nothing is submitted (status waiting): submit again when it ends."""
        from vibesynergy.coach_runner import replan
        from vibesynergy.mcp import roles
        from vibesynergy.query import plan_model, plan_proposals

        role = roles.current(engine)
        author = current_author() or "mcp"
        found = _call(plan_concepts.get, engine, concept_id)
        if found["status"] != plan_concepts.OPEN:
            raise ToolError(f"concept {concept_id} is {found['status']}: nothing to submit")
        may = role == roles.OWN
        if role == roles.PRIMARY:
            if (approval_id or "").strip():
                _call(plan_proposals.check_approval, engine, approval_id or "", author=author)
                may = True
            elif found.get("requested_by_athlete"):
                may = True
        if not may:
            return envelope(
                {
                    "status": "concept",
                    "written": False,
                    "concept_id": int(concept_id),
                    "note": (
                        "Kept as a concept: nothing changed in the plan. "
                        + (
                            "An advisory AI coach's concept is applied by the athlete."
                            if role == roles.ADVISORY
                            else "It applies at once when the athlete asked for it "
                            "(open the concept with requested_by_athlete and his words) or "
                            "with his approval_id; else he applies it himself."
                        )
                    ),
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
        out = _call(
            plan_concepts.submit,
            engine,
            concept_id,
            reason=reason,
            author=author,
            today=today(),
            horizon_end=_horizon_end(),
            own=role == roles.OWN,
        )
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

    @tool(WRITE, "plan.write")
    def vibesynergy_plan_concept_discard(concept_id: int) -> dict[str, Any]:
        """Set an open concept aside when the athlete does not want it (or a newer one
        replaces it). It stays listed as discarded and changed nothing in the plan. To keep
        a concept for later, do nothing: it stays open."""
        return envelope({"concept": _call(plan_concepts.discard, engine, concept_id)})
