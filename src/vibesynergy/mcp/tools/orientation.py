"""MCP tools: orientation (split from mcp/server.py)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from mcp.server.mcpserver.exceptions import ToolError

from vibesynergy import i18n
from vibesynergy.core.timeutil import Window, today_in
from vibesynergy.mcp.identity import current_author, current_label, current_scopes
from vibesynergy.mcp.server import (
    ICU_DELETE,
    ICU_WRITE,
    READ,
    WRITE,
    ToolKit,
    _date,
)
from vibesynergy.query import (
    best_source,
    catalog,
    coach,
    coach_handbook,
    coach_workouts,
    equipment,
    full_ai_changes,
    icu_plan,
    limits,
    model_run,
    plan_changes,
    predictions,
    race_events,
    sql,
    thresholds,
    views,
)
from vibesynergy.query import plan as plan_q

log = logging.getLogger(__name__)
# vibesynergy_model_runs(model_id=AI_COACH_RUNS): the AI coach's cost and cache report (#260).
AI_COACH_RUNS = "ai_coach"
# The built-in chat (#382): the plan changes the athlete asks for there are applied at once
# and recorded with their undo, named after this "app" in the change log.
CHAT_APP = "AI coach (chat)"
CHAT_TURN_TOOLS = (
    "vibesynergy_plan_session_set",
    "vibesynergy_plan_session_move",
    "vibesynergy_plan_session_skip",
    "vibesynergy_plan_week_set",
    "vibesynergy_plan_target_set",
)


def register(kit: ToolKit) -> None:
    rt = kit.rt
    engine = kit.engine
    settings = kit.settings
    tool = kit.tool
    today = kit.today
    window = kit.window
    envelope = kit.envelope
    _icu = kit._icu

    # Orientation ------------------------------------------------------------------------

    def _plan_method(warnings: list[str]) -> dict[str, Any] | None:
        from vibesynergy.query import plan_methods, plan_rules

        try:
            chosen = plan_rules.chosen(engine, today(), kit.settings.data_dir)
            return plan_methods.context(engine, chosen)
        except Exception as exc:  # the state still answers, and says the method is missing
            log.warning("coach state: the plan's method could not be read", exc_info=True)
            warnings.append(
                f"method could not be read ({type(exc).__name__}); read the plan with "
                "vibesynergy_plan_model and the method article with vibesynergy_kb_get"
            )
            return None

    @tool(READ, "read")
    def vibesynergy_coach_state() -> dict[str, Any]:
        """The athlete's coaching preferences: advice language, detail and tone, notes for
        the AI coach, and things to remember (availability, fixed moments, equipment). Plus
        VibeSynergy's races with their priority (the primary race is the next A race), the
        other events that matter to the plan (events, kinds in vibesynergy_event_add; add
        or change them with vibesynergy_event_add and vibesynergy_race_update), and
        contact_window: when an AI coach may reach the athlete (start, end, time zone,
        open_now, opens_at) and the one urgent safety exception;
        outside it write entries as usual but send him nothing. update_limit: the daily limit on
        automatic advice updates (limited, max_runs, runs_today); limited=false means no
        daily limit, only the monthly budget. limits: the athlete's
        limits in force (his words, the reading, in_force today; vibesynergy_limits for all
        and their history): train around them. The training plan is
        VibeSynergy's own (vibesynergy_plan_model); method is the training method it follows
        (its article to read with vibesynergy_kb_get, its adjust rules with the KB rules in
        use behind them, its intensity split and hard days), or null without one.
        """
        from vibesynergy.coach_runner import contact, triggers
        from vibesynergy.coach_runner import settings as runner_settings
        from vibesynergy.query import knowledge

        snap = coach.snapshot(engine)
        warnings: list[str] = []
        method = _plan_method(warnings)
        return envelope(
            {
                **snap,
                "active_profile": coach.profile_binding(snap),
                "races": plan_q.calendar_races(engine, today()),
                # Other events that matter to the plan (#91): camps, challenges, not available.
                "events": race_events.upcoming_events(engine, today()),
                # When an AI coach may reach the athlete (#119): keep to it.
                "contact_window": contact.state(rt),
                # The daily limit on automatic advice updates (#169).
                "update_limit": triggers.update_limit(rt, runner_settings.load(rt)),
                # The athlete's limits in force (#332): lasting conditions he trains around.
                # They narrow what the method offers and never loosen a safety rule; the
                # plan builder already applies them. History: vibesynergy_limits.
                "limits": limits.for_coach(engine, today()),
                # The method the plan follows (#331): its rules, never an article found by
                # the shape of its slug.
                "method": method,
                # An active plan article of before the plan builder still counts until it
                # is archived (#331): its slug and its rules in use, else null.
                "legacy_plan": knowledge.legacy_plan(engine),
                "note": coach.COACH_STATE_NOTE,
            },
            warnings=warnings,
        )

    @tool(READ, "read")
    def vibesynergy_coach_handbook(
        include_protocol: bool = True, include_rule_text: bool = False
    ) -> dict[str, Any]:
        """Read this first when you coach. The coach protocol (docs/COACH_PROTOCOL.md) for
        any AI coach: roles and what needs the athlete's akkoord, the morning, evening, weekly and
        insight runs, tool order, idempotency keys, privacy rules for public text, replies
        and failure handling. Plus, generated from the harness registry and this install's
        settings: the task register (every harness task with its triggers, scheduled time
        as due, days, context chain, contract, what it writes alone and what needs
        approval, last run and missing runs), approval (roles, write policy per tool,
        approval_id), contact_window (when you may reach the athlete), the active
        knowledge-base articles (slugs to read with vibesynergy_kb_get), the active rule ids
        (cite them in kb_rules), this connection's scopes against what the coach loop
        needs, and connection: your role next to other AI coaches (the athlete's own agent,
        primary AI coach or advisory AI coach), what that role may write, the author
        suffix for your idempotency keys and plan_horizon (the days, from today, that the
        AI coach adapts daily and may fill; the athlete sets it). include_protocol=false
        returns only the index and protocol_version, for later runs. include_rule_text=true
        puts each active rule's text in knowledge.rules, so one call gives every rule (or
        read a selection with vibesynergy_kb_rules).
        """
        from vibesynergy.mcp import roles

        role, author = roles.current(engine), current_author()
        suffix = roles.key_suffix(author)
        data, warnings = coach_handbook.handbook(
            engine,
            scopes=current_scopes(),
            include_protocol=include_protocol,
            include_rule_text=include_rule_text,
            rt=rt,
            connection={
                "role": role,
                "role_name": roles.ROLE_NAMES[role],
                "may": roles.ROLE_MAY[role],
                "author": author,
                "key_suffix": suffix,
                "idempotency_key_example": f"morning-{today().isoformat()}-{suffix}",
                "writes_daily_advice": role != roles.ADVISORY,
                # The plan horizon (#229): the days the AI coach adapts daily and may fill a
                # free slot of without a separate approval (the primary AI coach).
                "plan_horizon": _horizon_view(),
            },
        )
        return envelope(data, warnings=warnings)

    def _horizon_view() -> dict[str, Any]:
        from vibesynergy.query import horizon

        first, last = horizon.window(rt.settings.data_dir, today())
        return {
            "days": (last - first).days + 1,
            "from": first.isoformat(),
            "through": last.isoformat(),
        }

    @tool(WRITE, "plan.write")
    def vibesynergy_race_set_priority(
        source: str,
        source_id: str,
        priority: Literal["A", "B", "C"] | None = None,
        reason: str | None = None,
        approval_id: str | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
    ) -> dict[str, Any]:
        """Set one race to A, B or C (null: unset). Races are VibeSynergy's own (#111):
        source vibesynergy and source_id the race id, as vibesynergy_coach_state and
        vibesynergy_plan list them; a Garmin or intervals.icu id of the race's copy also
        works. The next A race is the primary race. A change in Garmin or intervals.icu
        never changes it. Like every race change (#229) it is stored with its reason (give
        one; without it "priority set to A" is stored) and an audit_id that
        vibesynergy_race_revert undoes, and goes through the same approval as
        vibesynergy_race_update: the athlete's own agent writes at once, an AI coach's own
        change is stored as a proposal (written: false) unless approval_id carries the
        athlete's approval, or requested_by_athlete with request_ref (his words, or
        comment:<id>) when he asked for it. A written change rebuilds the season plan from
        the first affected week at once (revision and notice quoting his request; the
        replan task fine-tunes it). Add, change or delete races with vibesynergy_race_add,
        _update and _delete."""
        from vibesynergy.query import plan_changes, race_events, race_priority

        try:
            ident = race_priority.race_id(engine, source, source_id)
        except LookupError as exc:
            raise ToolError(str(exc)) from exc
        try:
            request = full_ai_changes.request(rt, requested_by_athlete, request_ref)
        except plan_changes.ChangeError as exc:
            raise ToolError(str(exc)) from exc
        why = (reason or "").strip() or race_priority.default_reason(priority)
        before = plan_changes.race_state(engine, ident)
        try:
            out = _plan_write(
                "vibesynergy_race_set_priority",
                {"source": source, "source_id": source_id, "priority": priority},
                why,
                approval_id,
                requested=request is not None,
            )
        except race_events.RaceError as exc:
            raise ToolError(str(exc)) from exc
        data = out.get("data") or {}
        if "proposal" in data:
            return out
        followed = plan_changes.follow(
            rt,
            races=[(ident, before)],
            author=current_author() or "mcp",
            today=today(),
            request=request,
        )
        return envelope(
            {
                **data,
                "written": True,
                "revision": followed.get("revision"),
                "queued": followed.get("queued"),
                **(
                    {"queued_behind_revision": True, "revision_progress": followed["behind"]}
                    if followed.get("behind")
                    else {}
                ),
            }
        )

    @tool(READ, "read")
    def vibesynergy_icu_events(
        start: str | None = None,
        end: str | None = None,
        category: str | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        """The intervals.icu calendar as cached in VibeSynergy: its copy of the plan, for
        checking that copy and for the vibesynergy_icu_* write tools (event_id, external_id,
        version). Not the plan: advice, reports and the AI coach read VibeSynergy's plan
        (vibesynergy_plan, vibesynergy_plan_model) and never this. Default today to +28 days.
        category: WORKOUT, NOTE, TARGET, RACE_A/B/C. refresh=true fetches intervals.icu first.
        """
        first = _date(start) if start else today_in(settings.timezone)
        last = _date(end) if end else first + timedelta(days=28)
        if last < first:
            raise ToolError("end is before start.")
        if refresh:
            try:
                rt.sync.sync("intervals_icu", ["events"], Window(first, last))
            except Exception as exc:  # report, then still return the cache
                raise ToolError(f"intervals.icu sync failed: {exc}") from exc
        return envelope(
            {"events": icu_plan.list_events(engine, first, last, category)},
            span=Window(first, last),
        )

    @tool(READ, "read")
    def vibesynergy_weather(days: int = 9) -> dict[str, Any]:
        """Daily weather forecast (Open-Meteo, up to 14 days) for the place the athlete chose in
        Settings (location.kind "chosen"), else where they last trained outside, for outdoor or
        indoor choices. Independent of intervals.icu.

        Per day: temperature, wind and gusts (m/s), rain/snow (mm) and flags (rain, snow,
        gusts, cold). The flags are plain thresholds; decide outdoor or Zwift yourself.
        """
        from vibesynergy.query import activity_weather

        found = activity_weather.forecast(rt)
        days = max(1, min(int(days), 14))
        return envelope({**found, "days": found["days"][:days]})

    @tool(READ, "read")
    def vibesynergy_plan_model(
        start: str | None = None, end: str | None = None, include_superseded: bool = False
    ) -> dict[str, Any]:
        """The training plan as VibeSynergy's own model, the only plan (source vibesynergy):
        version, the sessions in the window (default today to +13 days) with their steps as
        intervals.icu text, and the weeks it touches with their note, targets and hours_detail
        (minutes:
        target_min,
        feasible_min/feasible_max = what the sessions can hold within the KB limits, counted_min,
        non_counting_min, reason when target and feasible differ: minima_above_target or
        maxima_below_target). A session that an earlier version took out (a rebuild's
        leftovers) is not listed; include_superseded=true adds them, marked superseded. A
        session skipped by hand stays, with status skipped. Change it
        with vibesynergy_plan_session_set / _move / _skip and vibesynergy_plan_week_set /
        vibesynergy_plan_target_set; intervals.icu gets a copy within minutes."""
        from vibesynergy.query import plan_model

        first = _date(start) if start else today()
        last = _date(end) if end else first + timedelta(days=13)
        return envelope(
            plan_model.view(
                engine,
                first,
                last,
                data_dir=rt.settings.data_dir,
                include_superseded=include_superseded,
            ),
            span=Window(first, last),
        )

    def _revision_running() -> dict[str, Any] | None:
        """The plan revision that runs now (#267), unless this call is that revision's own
        AI coach run."""
        from vibesynergy.coach_runner import contract as harness_contract
        from vibesynergy.coach_runner import replan

        if (harness_contract.current_run() or {}).get("task") == replan.TASK:
            return None
        return replan.running(rt)

    def _chat(confirmed: bool, confirmation: str | None, key: str | None) -> dict[str, Any] | None:
        if not confirmed:
            return None
        return {"confirmed": True, "confirmation": confirmation, "idempotency_key": key}

    def _chat_apply(
        name: str,
        arguments: dict[str, Any],
        reason: str,
        approval_id: str | None,
        chat: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """A change the athlete agreed to in the chat (#319): applied once when this app
        may (its setting) and the checks allow it; else ``(None, why)`` and it becomes a
        proposal as before. The athlete's own agent and an approval reference keep their
        own path."""
        from vibesynergy.mcp import identity, roles
        from vibesynergy.query import chat_approval, horizon

        role = roles.current(engine)
        if role == roles.OWN or (approval_id or "").strip():
            return None, []
        if full_ai_changes.holds(rt) is not None:
            return _full_ai_agreed(name, arguments, reason, chat)
        if role == roles.PRIMARY and name in limits.TOOLS:
            return None, []  # the primary AI coach writes a limit itself (#332)
        try:
            confirmation = chat_approval.clean_confirmation(chat.get("confirmation"))
        except chat_approval.ChatError as exc:
            raise ToolError(str(exc)) from exc
        client = identity.current_connection().client
        cleaned = {k: v for k, v in arguments.items() if v is not None}
        author = current_author() or "mcp"
        day = today()
        try:  # a replay first: what was applied stays applied once, setting or not
            key = chat_approval.key_for(name, cleaned, chat.get("idempotency_key"), day)
            found = chat_approval.replay(engine, author, key, name, cleaned)
        except chat_approval.ChatError as exc:
            raise ToolError(str(exc)) from exc
        if found is None and not chat_approval.enabled(engine, client):
            return None, ["setting_off"]
        if found is None:
            why = chat_approval.blockers(
                rt,
                name,
                cleaned,
                confirmation=confirmation,
                today=day,
                horizon=horizon.window(rt.settings.data_dir, day),
                revision_running=_revision_running() is not None,
            )
            if why:
                return None, why
            try:
                found = chat_approval.apply(
                    rt,
                    tool=name,
                    arguments=cleaned,
                    reason=reason,
                    confirmation=confirmation,
                    key=key,
                    author=author,
                    app=chat_approval.app_name(engine, client, current_label()),
                )
            except chat_approval.ChatError as exc:
                raise ToolError(str(exc)) from exc
        else:
            found = {**found, "replay": True}
        return _applied(found, name, cleaned), []

    def _full_ai_agreed(
        name: str, arguments: dict[str, Any], reason: str, chat: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """The same in full AI mode (#844): nobody sits next to an AI coach that wakes up by
        itself, so ``confirmation`` names the message the athlete wrote in VibeSynergy. It
        carries one change, his own yes, and needs no setting per app."""
        from vibesynergy.query import chat_approval, horizon, plan_concepts

        author, day = current_author() or "mcp", today()
        cleaned = {k: v for k, v in arguments.items() if v is not None}
        ref = "".join(str(chat.get("confirmation") or "").split())
        key = f"yes-{ref}"[: chat_approval.KEY_LIMIT]
        try:
            found = chat_approval.replay(engine, author, key, name, cleaned)
            if found is not None:
                return _applied({**found, "replay": True}, name, cleaned), []
            words, ref = full_ai_changes.agreement(rt, ref)
            why = chat_approval.blockers(
                rt,
                name,
                cleaned,
                confirmation=words,
                today=day,
                horizon=horizon.window(rt.settings.data_dir, day),
                revision_running=_revision_running() is not None,
            )
            if why:
                return None, why
            found = chat_approval.apply(
                rt,
                tool=name,
                arguments=cleaned,
                reason=reason,
                confirmation=words,
                key=key,
                author=author,
                app=chat_approval.app_name(engine, _client(), current_label()),
            )
        except (chat_approval.ChatError, plan_changes.ChangeError) as exc:
            raise ToolError(str(exc)) from exc
        plan_concepts.use_request(engine, ref, author=author, concept_id=0)
        return _applied(found, name, cleaned), []

    def _client() -> str:
        from vibesynergy.mcp import identity

        return identity.current_connection().client

    def _full_ai_apply(
        mode: dict[str, Any], name: str, arguments: dict[str, Any], reason: str
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """A change the holder of full AI mode makes by itself (#844): applied when its level
        and the checks allow it, else ``(None, why)`` and it becomes a proposal."""
        from vibesynergy.query import chat_approval, horizon

        day = today()
        cleaned = full_ai_changes.prepare(rt, name, arguments)
        why = full_ai_changes.blockers(
            rt,
            mode["level"],
            name,
            cleaned,
            today=day,
            horizon=horizon.window(rt.settings.data_dir, day),
            revision_running=_revision_running() is not None,
        )
        if why:
            return None, why
        try:
            found = full_ai_changes.apply(
                rt,
                name,
                cleaned,
                reason=reason,
                author=current_author() or "mcp",
                app=chat_approval.app_name(engine, _client(), current_label()),
            )
        except chat_approval.ChatError as exc:
            raise ToolError(str(exc)) from exc
        return _applied(found, name, cleaned), []

    def _applied(found: dict[str, Any], name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """The answer for a change applied from a chat (#319, #382): done, with its undo,
        and the plan checks' findings for the weeks it touched (not on a replay)."""
        result = found.get("result") or {}
        if not found.get("replay"):
            result = _with_findings(name, arguments, dict(result))
        if found.get("kind") == full_ai_changes.KIND:
            return envelope(
                {
                    **result,
                    "status": "applied",
                    "written": True,
                    "change_id": found["id"],
                    "version": found.get("version"),
                    "replay": bool(found.get("replay")),
                    "link": f"#/inbox?change={found['id']}",
                    "note": (
                        "Sent before and still in place: nothing changed again. "
                        if found.get("replay")
                        else "Applied by you in full AI mode. "
                    )
                    + "Fix what findings names, or say it to the athlete. Once you are done, "
                    "send one vibesynergy_chat_start message (kind change, changes: every "
                    "change_id) with what changed and why; it shows them with Undo.",
                }
            )
        return envelope(
            {
                **result,
                "status": "applied",
                "written": True,
                "change_id": found["id"],
                "version": found.get("version"),
                "replay": bool(found.get("replay")),
                "confirmation": found.get("confirmation"),
                "link": f"#/inbox?change={found['id']}",
                "undo": {
                    "how": "The athlete undoes it under Waiting for you (Undo on this "
                    "change, at link). If he asks you to, send this call with his new "
                    "agreement (athlete_confirmed, confirmation).",
                    "call": found.get("undo"),
                },
                "note": (
                    "Sent before with this idempotency key: nothing changed again. "
                    if found.get("replay")
                    else ""
                )
                + "Applied as agreed in the chat; the plan's change log shows your app, "
                "'agreed in chat' and the athlete's words. Tell the athlete it is done "
                "and that he can undo it.",
            }
        )

    def _chat_turn() -> dict[str, Any] | None:
        """The built-in chat's turn this call belongs to (#382), else None: what the athlete
        asks there is his own request."""
        from vibesynergy.coach_runner import contract as harness_contract

        run = harness_contract.current_run() or {}
        return run if run.get("task") == "chat" and run.get("message_id") else None

    def _chat_turn_apply(
        name: str, arguments: dict[str, Any], reason: str, turn: dict[str, Any]
    ) -> dict[str, Any]:
        """A plan change the athlete asked for in the built-in chat (#382): applied at once
        as his own request, recorded like a change agreed in an app's chat (#319), so the
        coach feed and Waiting for you show it with Undo. Only a change that cannot be made
        is refused (``chat_approval.VALIDITY``: a past day, beyond the plan horizon, a
        running revision), with the reason. The coaching checks (``chat_approval.FINDINGS``:
        a week's phase, kind or hours, the day's safety rules, a higher weekly target) never
        refuse: they come back as ``coaching_findings`` for the AI coach to weigh with the
        athlete."""
        import hashlib
        import json

        from vibesynergy.query import chat_approval, horizon

        cleaned = {k: v for k, v in arguments.items() if v is not None}
        digest = hashlib.sha256(
            json.dumps([name, cleaned], sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
        key = f"chat-{turn['message_id']}-{digest}"
        author = current_author() or "mcp"
        # The plan log's words: the athlete's message that asked for it, when it fits; else
        # a neutral line that names that message in the chat.
        words = " ".join(str(turn.get("request") or "").split())
        if not words or len(words) > chat_approval.CONFIRMATION_LIMIT:
            words = f"Asked in the chat (message {turn['message_id']})"
        findings: list[str] = []
        try:
            found = chat_approval.replay(engine, author, key, name, cleaned)
            if found is None:
                day = today()
                why = chat_approval.blockers(
                    rt,
                    name,
                    cleaned,
                    confirmation=words,
                    today=day,
                    horizon=horizon.window(rt.settings.data_dir, day),
                    revision_running=_revision_running() is not None,
                )
                refused = [c for c in why if c in chat_approval.VALIDITY]
                if refused:
                    raise ToolError(
                        "Not changed: "
                        + chat_approval.held_text(refused)
                        + ". Tell the athlete why, and what can be done instead."
                    )
                findings = [chat_approval.FINDINGS[c] for c in why if c in chat_approval.FINDINGS]
                found = chat_approval.apply(
                    rt,
                    tool=name,
                    arguments=cleaned,
                    reason=reason,
                    confirmation=words,
                    key=key,
                    author=author,
                    app=CHAT_APP,
                )
            else:
                found = {**found, "replay": True}
        except chat_approval.ChatError as exc:
            raise ToolError(str(exc)) from exc
        out = _applied(found, name, cleaned)
        if findings:
            out["data"]["coaching_findings"] = findings
            out["data"]["note"] += (
                " Findings for you to weigh: tell the athlete what you see in them, and adapt "
                "the change or ask him."
            )
        return out

    # The plan writes whose result carries the plan checks' findings for the weeks they
    # touched (#382): information for the AI coach to weigh, never a refusal.
    findings_tools = frozenset(
        {
            "vibesynergy_plan_session_set",
            "vibesynergy_plan_session_move",
            "vibesynergy_plan_week_set",
        }
    )

    def _with_findings(name: str, arguments: dict[str, Any], out: Any) -> Any:
        if name not in findings_tools or not isinstance(out, dict):
            return out
        from vibesynergy.query import plan_checks

        days = [arguments.get("date"), out.get("date"), out.get("from_date")]
        weeks = [arguments.get("week")] if name == "vibesynergy_plan_week_set" else []
        return {
            **out,
            "findings": plan_checks.after_write(engine, rt.settings.data_dir, days, weeks),
        }

    def _plan_write(
        name: str,
        arguments: dict[str, Any],
        reason: str,
        approval_id: str | None,
        *,
        requested: bool = False,
        chat: dict[str, Any] | None = None,
        scope: str = "plan.write",
    ) -> dict[str, Any]:
        """One plan tool call: written when it is approved for this connection's role,
        else stored as a proposal (query.plan_proposals, #118). ``chat``: the athlete's
        agreement in the chat (#319), applied at once when the app may and the checks
        allow it. ``scope``: the scope the write needs (a limit: diary.write)."""
        from vibesynergy.mcp.scopes import scope_denied
        from vibesynergy.query import horizon, plan_model, plan_proposals

        author = current_author() or "mcp"
        held_because: list[str] = []
        mode = full_ai_changes.holds(rt)
        window = horizon.window(rt.settings.data_dir, today())
        turn = _chat_turn()
        if turn is not None and name in CHAT_TURN_TOOLS:
            return _chat_turn_apply(name, arguments, reason, turn)
        if chat and chat.get("confirmed"):
            applied, held_because = _chat_apply(name, arguments, reason, approval_id, chat)
            if applied is not None:
                return applied
        by_itself = (
            mode is not None
            and mode["level"] != full_ai_changes.ASK
            and name in (*full_ai_changes.SESSION_TOOLS, *full_ai_changes.WEEK_TOOLS)
            and not (approval_id or "").strip()
            and not held_because
        )
        if mode is not None and by_itself and "plan.write" in current_scopes():
            applied, held_because = _full_ai_apply(mode, name, arguments, reason)
            if applied is not None:
                return applied
        held = plan_proposals.gate(
            engine,
            name,
            arguments,
            reason=reason,
            approval_id=approval_id,
            author=author,
            author_name=current_label(),
            # What the checks of full AI mode held back is no standing approval either.
            horizon=None if held_because and by_itself else window,
            requested=requested,
            full_ai=mode is not None,
        )
        if held is not None:
            if held_because:
                held["held_because"] = held_because
                held["note"] = (
                    ("Waits for the athlete: " if by_itself else "Not applied from the chat: ")
                    + full_ai_changes.held_text(held_because)
                    + ". "
                    + held["note"]
                )
            return envelope(held)
        if scope not in current_scopes():
            raise ToolError(scope_denied(scope))
        if (approval_id or "").strip():
            # The plan version says it carries the athlete's yes: a revision keeps it (#229).
            approved = i18n.translator(plan_changes.plan_language(rt.settings.data_dir))(
                "approved by the athlete, {ref}", ref=(approval_id or "").strip()
            )
            reason = f"{reason} ({approved})"
        if name not in limits.TOOLS and _revision_running() is not None:
            # A plan revision runs (#267): the change waits for it and is carried out when
            # it ends, on the plan it leaves.
            from vibesynergy.coach_runner import replan

            found = replan.hold(
                rt,
                {
                    "kind": "tool",
                    "name": name,
                    "arguments": arguments,
                    "author": author,
                    "reason": reason,
                },
            )
            return envelope(
                {
                    "written": False,
                    "queued_behind_revision": True,
                    "revision_progress": found,
                    "summary": replan.summary(found),
                    "note": "Carried out by itself when the running revision ends; do not "
                    "send it again.",
                }
            )
        out = plan_proposals.execute(engine, name, arguments, author=author, reason=reason, rt=rt)
        out = _with_findings(name, arguments, out)
        plan_model.mirror_soon(rt.jobs)
        warnings = out.pop("warnings", None) if name in limits.TOOLS else None
        return envelope(out, warnings=warnings) if warnings else envelope(out)

    # Limits (#332): lasting conditions to train around, next to the complaints. A limit
    # changes the plan, so its writes are plan tools: the athlete's own agent and the
    # primary AI coach write at once (the history names who, the plan revision has undo);
    # an advisory AI coach proposes, or applies what the athlete agreed to in the chat when
    # its app may (#319).

    def _limit_write(
        name: str,
        arguments: dict[str, Any],
        reason: str | None,
        approval_id: str | None,
        chat: dict[str, Any] | None,
    ) -> dict[str, Any]:
        cleaned = {k: v for k, v in arguments.items() if v is not None and v is not False}
        return _plan_write(
            name,
            cleaned,
            (reason or "").strip() or "the athlete's limit",
            approval_id,
            chat=chat,
            scope="diary.write",
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_limit_add(
        text: str,
        injury_id: str | None = None,
        confirm_sports: bool = False,
        reason: str | None = None,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Add a limit in the athlete's own words, as one text: a request or a question
        ("no overhead pressing for now, my shoulder needs rest"; "no runs until 15 March,
        my physio's advice"). Only what he said. injury_id: the complaint it came from.
        VibeSynergy reads the text (understood). A sport pause it reads is only a suggestion
        until he confirms it: confirm_sports=true when he explicitly asked to pause that
        sport. Rights: the athlete's own agent and the primary AI coach add it at once (the
        history names your app); the plan follows as one revision with undo. An advisory AI
        coach's limit is a proposal the athlete approves under Waiting for you (status
        waiting), or, when he agreed in the chat and his setting lets your app apply such
        changes, athlete_confirmed=true with confirmation (his own words of agreement) and
        an idempotency_key applies it at once with undo. warnings say when it would leave
        too little of the plan."""
        return _limit_write(
            "vibesynergy_limit_add",
            {"text": text, "injury_id": injury_id, "confirm_sports": confirm_sports},
            reason,
            approval_id,
            _chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_limit_change(
        limit_id: str,
        text: str | None = None,
        reading: dict[str, Any] | None = None,
        confirm_sports: bool = False,
        reason: str | None = None,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Change a limit: text is a new wording by the athlete (read again), reading is
        your corrected reading of his words, confirm_sports confirms the sport pauses
        suggested from them. reading: {"sports": [run, ride, swim, strength, mobility,
        core] it pauses, "suggested_sports": [...], "exercises": [{"code": a Garmin exercise
        code or category such as PLYO, SQUAT or LUNGE/WALKING_LUNGE, or "label_contains":
        words in the method's exercise label, "label", "action": "exclude", "adjust" or
        "allow", "said": his words for it, "instead": {"code": CATEGORY/NAME, "label"} only
        with exclude: the exercise he does in its place, e.g. a machine press for push-ups}],
        "until": YYYY-MM-DD or null, "review_on",
        "kind": "advised", "preference" or null, "temporary", "note"}. Per limit the most
        specific rule wins per exercise ("SQUAT exclude" with "SQUAT/GOBLET_SQUAT allow"
        keeps the goblet squat). The text stays the source. Rights as for
        vibesynergy_limit_add: the athlete's own agent and the primary AI coach change it at
        once, a corrected reading included (the history keeps the old and new reading and
        names your app); an advisory AI coach proposes or applies a chat agreement. The plan
        follows as one revision with undo."""
        if reading is not None:
            try:
                limits.check_reading(reading)  # refused now, not when the athlete approves it
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
        return _limit_write(
            "vibesynergy_limit_change",
            {
                "limit_id": limit_id,
                "text": text,
                "reading": reading,
                "confirm_sports": confirm_sports,
            },
            reason,
            approval_id,
            _chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(WRITE, "diary.write")
    def vibesynergy_limit_end(
        limit_id: str,
        reason: str | None = None,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """End a limit on the athlete's word. It stays in the history as ended, never
        deleted. An advised limit ended before its date needs reason: who cleared it, or
        that it is his own decision. Rights as for vibesynergy_limit_add. The plan follows:
        the season is built again as the method has it; past sessions never change. There
        is no separate return ramp: the revision's cause reaches the AI coach's replan run,
        which eases a paused sport back in."""
        return _limit_write(
            "vibesynergy_limit_end",
            {"limit_id": limit_id, "reason": reason},
            reason,
            approval_id,
            _chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_session_set(
        reason: str,
        date: str,
        name: str = "",
        description: str = "",
        sport: str | None = None,
        session_id: str | None = None,
        slot: str | None = None,
        approval_id: str | None = None,
        template_id: str | None = None,
        template_params: dict[str, float] | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create or change one session in VibeSynergy's plan (only when vibesynergy_plan_model says
        source vibesynergy). description is intervals.icu step text (cue first, then steps);
        unknown steps are refused. Or pass template_id (and template_params) from
        vibesynergy_workout_library instead of description (an own workout of the athlete
        is own:<slug>; it has no template_params): VibeSynergy builds the text from
        the workout method in the knowledge base, or reads it from the own workout, and
        records the template and method version, so vibesynergy_workout_rerender can rebuild
        it after a method change (name and sport default to the template's). The change
        reaches intervals.icu (and from there Zwift) and Garmin within minutes; changes
        made in intervals.icu itself are put back. Keep the week note and week targets in
        step (COACH-5). slot names a new
        session's id; slots ms1-swim, ms2-ride, ms3-run (ms<n>-<sport>, msb1-... for a second
        one that day) link that day's sessions into one multisport in that order: a
        triathlon, duathlon or brick, one Garmin multisport workout. approval_id: the
        athlete's approval, see vibesynergy_coach_handbook (connection); without it an AI
        coach's change is stored as a proposal (written: false). Only the primary AI coach
        adding a new session (no session_id) in a slot that held none, on a day inside the
        plan horizon (today and the next days, Settings → Plan; vibesynergy_coach_handbook),
        in a week that has its note, needs none. sport is intervals.icu's type: Run,
        TrailRun, VirtualRun, Ride, VirtualRide, MountainBikeRide, GravelRide, Swim,
        OpenWaterSwim, WeightTraining, Workout, Walk, Hike, Yoga, Rowing, NordicSki or Other;
        running, cycling, strength, mobility and the like are stored as that type, anything
        else is refused. A mobility session (Yoga, template mobility_*) is light load: add,
        move or skip it like any session, never on a hard day; a core and stability session
        (WeightTraining, slot core, template core_*) is light to moderate load with the same
        rules. The session reaches
        Garmin from the plan itself, also when intervals.icu refuses its copy.
        athlete_confirmed=true with confirmation (the athlete's own words of agreement, at
        most 200 characters) and idempotency_key: a change he explicitly agreed to in this chat is
        applied at once (status applied, change_id, undo) when he allowed this app to in
        Settings and the safety checks pass; else it is a proposal (status waiting,
        proposal_id, link) with held_because. Ask him first; never assume a yes."""
        from vibesynergy.query import (
            own_workouts,
            workout_library,
            workout_method,
            workout_rerender,
        )

        template = None
        if template_id:
            if description.strip():
                raise ToolError("pass description or template_id, not both")
            method = equipment.athlete(workout_method.load(engine), kit.settings.data_dir)
            try:
                if own_workouts.is_own(template_id):  # the athlete's own workout (#443)
                    built = own_workouts.render(engine, template_id)
                else:
                    built = workout_library.render(
                        template_id,
                        "nl",
                        method,
                        on=_date(date),
                        **(template_params or {}),
                    )
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
            description = built["text"]
            name = name.strip() or built["name"]
            sport = sport or built["type"]
            template = workout_rerender.stamp(built, method, "nl")
            if built["sport"] == "core" and not slot and not session_id:
                slot = "core"  # a new core session is its own family in plan vs done (#250)
        elif not description.strip():
            raise ToolError("description (intervals.icu text) or template_id is required")
        if not name.strip():
            raise ToolError("name is required")
        from vibesynergy.query import garmin_strength, plan_model, self_contained

        try:  # before the gate, so an incomplete session is never stored as a proposal
            self_contained.refuse(description)
            # A session of a delivered sport without its block or steps (#445).
            garmin_strength.refuse_off_watch(
                sport or plan_model.stored_sport(engine, session_id), description
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return _plan_write(
            "vibesynergy_plan_session_set",
            {
                "date": date,
                "name": name,
                "description": description,
                "sport": sport,
                "session_id": session_id,
                "slot": slot,
                "template": template,
            },
            reason,
            approval_id,
            chat=_chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_workout_rerender(
        reason: str,
        from_date: str,
        dry_run: bool = True,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Build the planned sessions from from_date again with the current workout method
        (knowledge-base article workout-method), after an approved change to it. Only
        sessions still planned and dated after today that a template built (written with
        template_id, or text exactly as a template gives it); a session written or changed
        by hand stays, and done sessions never change. dry_run (default) lists each change
        (before and after); dry_run=false writes each one as vibesynergy_plan_session_set
        with its session_id, so the usual approval applies: the athlete's own agent writes,
        the primary AI coach needs approval_id, and otherwise each change is stored as a
        proposal the athlete approves under Waiting for you. Written changes reach
        intervals.icu, Zwift and Garmin within minutes."""
        from vibesynergy.query import workout_rerender

        try:
            found = workout_rerender.changes(
                engine, _date(from_date), today(), data_dir=kit.settings.data_dir
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        if dry_run:
            return envelope({**found, "written": False, "dry_run": True})
        results = []
        for change in found["changes"]:
            args = {
                "date": change["date"],
                "name": change["name"],
                "description": change["description"],
                "sport": change["sport"],
                "session_id": change["session_id"],
                "template": change["template"],
            }
            out = _plan_write("vibesynergy_plan_session_set", args, reason, approval_id)
            results.append({"session_id": change["session_id"], "result": out.get("data", out)})
        return envelope({**found, "dry_run": False, "results": results})

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_session_move(
        reason: str,
        session_id: str,
        date: str,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Move one planned session in VibeSynergy's plan to another day (only when
        vibesynergy_plan_model says source vibesynergy). Its intervals.icu copy moves within
        minutes. Keep the week's note and targets in step (COACH-5). approval_id: the
        athlete's approval; without it an AI coach's move is stored as a proposal.
        athlete_confirmed=true with confirmation (the athlete's own words of agreement, at
        most 200 characters) and idempotency_key: a change he explicitly agreed to in this chat is
        applied at once (status applied, change_id, undo) when he allowed this app to in
        Settings and the safety checks pass; else it is a proposal (status waiting,
        proposal_id, link) with held_because. Ask him first; never assume a yes."""
        return _plan_write(
            "vibesynergy_plan_session_move",
            {"session_id": session_id, "date": date},
            reason,
            approval_id,
            chat=_chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_session_skip(
        reason: str,
        session_id: str,
        approval_id: str | None = None,
        put_back: bool = False,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Take one planned session out of VibeSynergy's plan (only when vibesynergy_plan_model
        says source vibesynergy). Its intervals.icu copy is removed within minutes; the
        session stays in the plan's history. put_back=true does the reverse: a skipped
        session goes back in the plan exactly as it was before the skip (same workout, same
        day), and intervals.icu and Garmin get it again within minutes; refused with the
        reason when its day is past or it was changed or replaced since the skip.
        approval_id: the athlete's approval; without it an AI coach's change is stored as a
        proposal.
        athlete_confirmed=true with confirmation (the athlete's own words of agreement, at
        most 200 characters) and idempotency_key: a change he explicitly agreed to in this chat is
        applied at once (status applied, change_id, undo) when he allowed this app to in
        Settings and the safety checks pass; else it is a proposal (status waiting,
        proposal_id, link) with held_because. Ask him first; never assume a yes."""
        arguments: dict[str, Any] = {"session_id": session_id}
        if put_back:
            arguments["put_back"] = True
        return _plan_write(
            "vibesynergy_plan_session_skip",
            arguments,
            reason,
            approval_id,
            chat=_chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_week_set(
        reason: str,
        week: int,
        note: str | None = None,
        phase: str | None = None,
        kind: str | None = None,
        hours: dict[str, float] | None = None,
        targets: dict[str, dict[str, float | None]] | None = None,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Change one week of VibeSynergy's plan in one plan version (only when
        vibesynergy_plan_model says source vibesynergy): its note (intent and structure) and
        its season layer (#229): phase (base, build, peak, taper, recovery, race, or the
        plan's own word), kind (load, recovery, taper or race), hours per sport
        ({"run": 3.5, "ride": 4}; it sets the week's hours label too) and weekly targets per
        sport ({"run": {"time_s": 12600}}; no values removes that target). Only what you give
        changes; note "" clears the note. Write the note in the shape of the knowledge-base
        article coach-writing-style (title, lead, Totals, Per day, Watch out, Next): the
        portal shows it as an ordered card. It reaches intervals.icu within minutes. Change the
        week's sessions with it (COACH-5). approval_id: the athlete's approval; without it
        an AI coach's change is stored as a proposal.
        athlete_confirmed=true with confirmation (the athlete's own words of agreement, at
        most 200 characters) and idempotency_key: a change he explicitly agreed to in this chat is
        applied at once (status applied, change_id, undo) when he allowed this app to in
        Settings and the safety checks pass; else it is a proposal (status waiting,
        proposal_id, link) with held_because. Ask him first; never assume a yes."""
        arguments: dict[str, Any] = {"week": week, "note": note, "targets": targets}
        for key, value in (("phase", phase), ("kind", kind), ("hours", hours)):
            if value is not None:
                arguments[key] = value
        return _plan_write(
            "vibesynergy_plan_week_set",
            arguments,
            reason,
            approval_id,
            chat=_chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(READ, "read")
    def vibesynergy_plan_revisions(
        revision_id: int | None = None, limit: int = 5
    ) -> dict[str, Any]:
        """The plan's revisions (#229): each rewrite of the season, applied at once as one plan
        version. Per revision: cause, reason, status (applied or reverted), flags (what its
        entry says: large_beyond_horizon, no_clear_cause, a chosen setting that did not fit,
        a KB rule that is missing), the per-week before and after, and the athlete's
        comments. Read the comments before you change the plan again: adapt to them with a
        new change. revision_id: one revision with every item's full state before and after.
        Undo one with vibesynergy_plan_revision_revert.

        progress (#267): whether a revision is running now (step 1 the plan builder, 2 the
        AI coach's fine-tuning, 3 the copy to intervals.icu and Garmin), when it started and
        how many changes wait for it, with a one-line summary. While one runs, your direct
        plan changes and race or setting changes wait for it (queued_behind_revision) and
        are carried out when it ends: do not send them again. A flag "interrupted" on a
        revision: a newer change stopped its fine-tuning."""
        from vibesynergy.coach_runner import replan
        from vibesynergy.query import plan_revision

        found = replan.progress(rt)
        progress = {**found, "summary": replan.summary(found)}
        if revision_id is not None:
            try:
                return envelope(
                    {"revision": plan_revision.get(engine, revision_id), "progress": progress}
                )
            except LookupError as exc:
                raise ToolError(str(exc)) from exc
        return envelope({"revisions": plan_revision.latest(engine, limit), "progress": progress})

    @tool(READ, "read")
    def vibesynergy_plan_check(
        revision_id: int | None = None,
        from_week: int | None = None,
        to_week: int | None = None,
    ) -> dict[str, Any]:
        """Check the plan as it is now against the plan invariants (#382): the same checks
        the plan builder's audit runs, here on any plan, whoever made it (the builder, you,
        another app, the athlete by hand). Information for you to weigh with the athlete:
        no finding blocks, refuses or changes anything. revision_id: only the weeks that
        revision touched; from_week and to_week: a range of plan weeks; neither: the whole
        plan. Per finding: id (the invariant), where (week, monday, date, session_id, name;
        also_on: other days with the same session text), found (what was found, en and nl),
        seen (the raw line), check (the invariant in one line), severity ("likely a problem"
        or "worth a look"), named (the plan's own notes already tell the athlete) and
        rests_on (the knowledge-base rule, its value and reason, or the athlete's setting).
        not_checked lists each invariant that did not run, or ran on part of the plan, with
        what it lacks (a stored plan keeps no session roles for hand-written sessions, for
        instance). coverage counts the rules: checked, partly, not_checked and
        not_applicable, with a statement: no finding is no approval for the rules not
        checked, so say how many were not checked. The plan writes return the findings for the
        weeks they touched as findings; call this for the whole picture."""
        from vibesynergy.query import plan_checks

        weeks = None
        if from_week is not None or to_week is not None:
            low = from_week if from_week is not None else 1
            high = to_week if to_week is not None else 10**6
            if high < low:
                raise ToolError("to_week comes before from_week")
            weeks = (low, high)
        try:
            found = plan_checks.check(
                engine, rt.settings.data_dir, revision=revision_id, weeks=weeks
            )
        except LookupError as exc:
            raise ToolError(str(exc)) from exc
        return envelope(found)

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_revision_revert(
        reason: str,
        revision_id: int,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Undo a whole plan revision in one new plan version: every week, target and session
        it touched goes back to its state before; an item changed again since, or now in the
        past, is kept and listed. approval_id: the athlete's approval; without it an AI
        coach's undo is stored as a proposal. A whole revision is never applied from a chat:
        with athlete_confirmed it is still a proposal (held_because tool)."""
        return _plan_write(
            "vibesynergy_plan_revision_revert",
            {"revision_id": revision_id},
            reason,
            approval_id,
            chat=_chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(READ, "read")
    def vibesynergy_plan_replan_preview(
        from_date: str | None = None, release_agreed: bool = False, to_date: str | None = None
    ) -> dict[str, Any]:
        """What the plan builder's replan would do, before anyone runs it (#643): the same
        deterministic step the built-in AI coach's replan task starts with, as a dry run
        from a day on (default next Monday; not in the past). Nothing is written. The
        builder reads the settings, races, limits and recent training and rebuilds the
        season layer from that day, keeping past days, agreements and hand edits. Returns
        per week phase, kind and hours before and after, the sessions added, moved,
        changed or taken out, the counts, the warnings (a chosen setting that did not fit,
        a missing KB rule, a race block that does not fit), start_point and horizon_end;
        error says why there is nothing to show (no plan, no race). release_agreed (default
        false): also rebuild the weeks that are agreed only because a plan revision was applied
        (a settings change does not reach them, the revision's hours_cap flag says so); the
        athlete's own single-session edits stay. released lists the agreed weeks that would
        change. to_date (#807): a local replan, for a small change such as a B or C race: the
        sessions after that day stay exactly as stored, and what the build would have changed
        there is named in the warnings, not applied. Run it for real with
        vibesynergy_plan_replan_apply."""
        from vibesynergy.query import plan_replan

        try:
            found = plan_replan.preview(
                engine,
                rt.settings.data_dir,
                today(),
                from_day=_date(from_date) if from_date else None,
                release_agreed=release_agreed,
                to_day=_date(to_date) if to_date else None,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        token = _replan_token(from_date, release_agreed, to_date, found)
        return envelope({**found, "token": token})

    def _replan_token(
        from_date: str | None, release_agreed: bool, to_date: str | None, found: dict[str, Any]
    ) -> str:
        from vibesynergy.query import plan_changes

        inputs = {
            "from_date": from_date or None,
            "release_agreed": bool(release_agreed),
            "to_date": to_date or None,
        }
        return plan_changes.token(engine, rt.settings.data_dir, today(), inputs, found)

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_replan_apply(
        reason: str,
        from_date: str | None = None,
        approval_id: str | None = None,
        due_key: str | None = None,
        release_agreed: bool = False,
        to_date: str | None = None,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
        preview_token: str | None = None,
    ) -> dict[str, Any]:
        """Run the plan builder's replan (#643): the deterministic step the
        built-in AI coach's replan task starts with, from from_date (default next Monday) as one
        plan revision with your reason as its cause, a notice and one undo
        (vibesynergy_plan_revision_revert). Preview it first with
        vibesynergy_plan_replan_preview. The builder changes no setting and no race; fine-tune
        the revision afterwards with the plan tools and read vibesynergy_plan_check (the
        result carries its findings). A plan tool: the athlete's own agent writes at once, the
        primary AI coach needs approval_id, an advisory one (or no approval) is stored as a
        proposal (written false). A whole-season rebuild is never applied from a chat: with
        athlete_confirmed it is still a proposal (held_because tool). release_agreed (default
        false): also rebuild the weeks that are agreed only because a plan revision was applied
        (the answer to the hours_cap flag "say so if you want them adapted"); his own
        single-session edits stay; preview it first (released lists the agreed weeks that
        change). With release_agreed, requested_by_athlete and request_ref (his words, or
        comment:<id>) the primary AI coach writes it at once as one revision with undo, like
        a settings change he asked for; without them it needs approval_id or is a proposal.
        due_key: the
        idempotency_key of a coach.due of task replan (vibesynergy_events) that you are
        answering: the run is logged (owner mcp agent), the pending changes are taken and the
        built-in AI coach does not replan that batch again; sent again with the same due_key
        nothing is built twice (replay true, the earlier revision). to_date (#807): a local
        replan, the sessions after that day stay as stored (preview it first). While another
        revision runs the call waits for it (queued_behind_revision). preview_token: the token
        of vibesynergy_plan_replan_preview with the same from_date, to_date and
        release_agreed; when the plan, the settings or the races changed since, nothing is
        written (written false, changed true) and the answer is the new preview with a new
        token to confirm. A reason is required."""
        if not (reason or "").strip():
            raise ToolError("a reason is required")
        from vibesynergy.query import plan_changes, plan_replan

        if (preview_token or "").strip():
            try:
                now = plan_replan.preview(
                    engine,
                    rt.settings.data_dir,
                    today(),
                    from_day=_date(from_date) if from_date else None,
                    release_agreed=release_agreed,
                    to_day=_date(to_date) if to_date else None,
                )
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
            fresh = _replan_token(from_date, release_agreed, to_date, now)
            if fresh != (preview_token or "").strip():
                return envelope(
                    {
                        "written": False,
                        "changed": True,
                        "note": "The plan changed since you looked: nothing was written. "
                        "This is what would change now; send its token to confirm.",
                        "preview": {**now, "token": fresh},
                    }
                )

        try:
            request = full_ai_changes.request(rt, requested_by_athlete, request_ref)
        except plan_changes.ChangeError as exc:
            raise ToolError(str(exc)) from exc
        arguments: dict[str, Any] = {}
        if from_date:
            arguments["from_date"] = _date(from_date).isoformat()
        if release_agreed:
            arguments["release_agreed"] = True
        if to_date:
            arguments["to_date"] = _date(to_date).isoformat()
        if request:
            arguments["request"] = request
        if (due_key or "").strip():
            from vibesynergy.coach_runner import trigger_inbox

            # The key goes with the call, so a proposal the athlete approves later logs
            # the run and takes the pending changes too (plan_proposals.execute).
            arguments["due_key"] = (due_key or "").strip()
            earlier = trigger_inbox.mcp_replan_done(rt, due_key or "")
            if earlier is not None:
                # Sent again (a retry), or the built-in AI coach took that batch: one
                # replan per coach.due, so nothing is built a second time.
                return envelope(
                    {
                        "written": False,
                        "replay": True,
                        "revision": earlier["revision"],
                        "run_id": earlier["run_id"],
                        "note": "This coach.due was answered already: nothing changed "
                        "again. Leave due_key out for a replan of your own.",
                    }
                )
        return _plan_write(
            "vibesynergy_plan_replan_apply",
            arguments,
            reason,
            approval_id,
            requested=request is not None,
            chat=_chat(athlete_confirmed, confirmation, idempotency_key),
        )

    @tool(WRITE, "coach.write")
    def vibesynergy_revision_comment(revision_id: int, text: str) -> dict[str, Any]:
        """Add a comment to a plan revision ("Commentaar geven"), for the athlete's own agent
        or to answer one of his comments. It changes nothing in the plan."""
        from vibesynergy.query import plan_revision

        try:
            found = plan_revision.add_comment(
                engine, revision_id, text, author=current_author() or "mcp"
            )
        except LookupError as exc:
            raise ToolError(str(exc)) from exc
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return envelope({"comment": found})

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_revision_tune(
        reason: str,
        sessions: list[dict[str, Any]] | None = None,
        weeks: list[dict[str, Any]] | None = None,
        targets: list[dict[str, Any]] | None = None,
        answers: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Only in the AI coach's replan run inside VibeSynergy (task "Schema herzien",
        #229): fine-tune that run's plan revision, applied at once without approval. The
        changes go into the same revision (one entry, one notice, one undo); without a
        revision yet, the first call makes one with the run's cause. Anywhere else it is
        refused: use the plan tools.

        sessions: {"session_id"?, "date", "name"?, "sport"?, "description"?, "template_id"?,
        "template_params"?} to add or change one (template_id from
        vibesynergy_workout_library builds the text from the workout method), or
        {"session_id", "remove": true} to take one out. Every session is complete on its
        own. weeks: {"monday", "note"?, "phase"?, "kind"?, "hours"?} (only what you give
        changes). targets: {"monday", "sport", "time_s"?, "distance_m"?, "load"?} (no values
        removes it). answers: {"comment_id", "answer"}: your answer to one of the athlete's
        comments on a revision; it is stored with the comment. reason: why, in one or two
        sentences for the athlete; it is added to the revision's entry. Never a day on or
        before today, an ended week, an agreement or the athlete's own session."""
        from vibesynergy.coach_runner import contract as harness_contract
        from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
        from vibesynergy.query import plan_concepts, plan_revision

        under = harness_contract.current_run()
        if not under or under.get("task") != "replan":
            raise ToolError(
                "vibesynergy_revision_tune works only in the AI coach's replan run inside "
                "VibeSynergy. Change the plan with vibesynergy_plan_session_set, "
                "vibesynergy_plan_week_set and vibesynergy_plan_target_set."
            )
        if not (reason or "").strip():
            raise ToolError("a reason is required")
        try:
            items, week_items, target_items = plan_concepts.parse_items(
                engine,
                sessions=sessions,
                weeks=weeks,
                targets=targets,
                language=plan_changes.plan_language(rt.settings.data_dir),
                data_dir=rt.settings.data_dir,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        day = today()
        horizon_end = (
            _date(str(under["horizon_end"]))
            if under.get("horizon_end")
            else day + timedelta(days=8)
        )
        out: dict[str, Any] = {"revision": under.get("revision"), "changed": None}
        from vibesynergy.query import plan_checks

        # The days of the sessions this call removes or moves, before it does (#382): the
        # weeks they leave are checked too.
        left = plan_checks.session_dates(engine, [i["id"] for i in items if i.get("id")])
        try:
            if items or week_items or target_items:
                if under.get("revision"):
                    found = plan_revision.amend(
                        engine,
                        int(under["revision"]),
                        reason=reason,
                        author=RUNNER_AUTHOR,
                        today=day,
                        horizon_end=horizon_end,
                        weeks=week_items,
                        targets=target_items,
                        sessions=items,
                    )
                else:
                    found = plan_revision.apply(
                        engine,
                        reason=reason,
                        author=RUNNER_AUTHOR,
                        cause=under.get("cause") or {"kind": "replan"},
                        today=day,
                        horizon_end=horizon_end,
                        weeks=week_items,
                        targets=target_items,
                        sessions=items,
                    )
                    if found.get("revision"):
                        under["revision"] = found["revision"]
                out = {
                    "revision": found.get("revision") or under.get("revision"),
                    "changed": found.get("counts"),
                    "flags": found.get("flags"),
                    "weeks": found.get("weeks"),
                    # The plan checks on the weeks this call touched (#382): information.
                    "findings": plan_checks.after_write(
                        engine,
                        rt.settings.data_dir,
                        [i.get("date") for i in items]
                        + left
                        + [i["monday"] for i in week_items]
                        + [i["monday"] for i in target_items],
                    ),
                }
                # A week this call changed whose note stays as it was (#788): said here, so
                # the same run rewrites it.
                stale = sorted(
                    {
                        str(w)
                        for flag in found.get("flags") or []
                        if flag.get("kind") == "week_note_stale"
                        for w in flag.get("weeks") or []
                    }
                )
                if stale:
                    out["stale_notes"] = stale
                    out["note"] = (
                        "The weeks' notes no longer fit their sessions or hours (stale_notes): "
                        "rewrite each from the planned sessions with weeks (monday and note)."
                    )
                # No mirror here: the run queues one mirror of the whole revision when it
                # ends (``replan.after_run``, #229 phase 4).
            answered = []
            for raw in answers or []:
                if not isinstance(raw, dict) or not raw.get("comment_id"):
                    raise ToolError("each answer needs its comment_id")
                answered.append(
                    plan_revision.answer_comment(
                        engine,
                        int(raw["comment_id"]),
                        str(raw.get("answer") or ""),
                        run_id=under.get("run_id"),
                    )
                )
            out["answered"] = answered
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return envelope(out)

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_plan_target_set(
        reason: str,
        week: int,
        sport: str,
        time_s: float | None = None,
        distance_m: float | None = None,
        load: float | None = None,
        approval_id: str | None = None,
        athlete_confirmed: bool = False,
        confirmation: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Set one weekly target in VibeSynergy's plan: sport (run, ride, swim, …) with time in
        seconds, distance in metres and/or load; none of them removes the target. Only when
        vibesynergy_plan_model says source vibesynergy; it reaches intervals.icu within minutes.
        approval_id: the athlete's approval; without it an AI coach's change is stored as a
        proposal.
        athlete_confirmed=true with confirmation (the athlete's own words of agreement, at
        most 200 characters) and idempotency_key: a change he explicitly agreed to in this chat is
        applied at once (status applied, change_id, undo) when he allowed this app to in
        Settings and the safety checks pass; else it is a proposal (status waiting,
        proposal_id, link) with held_because. Ask him first; never assume a yes."""
        return _plan_write(
            "vibesynergy_plan_target_set",
            {
                "week": week,
                "sport": sport,
                "time_s": time_s,
                "distance_m": distance_m,
                "load": load,
            },
            reason,
            approval_id,
            chat=_chat(athlete_confirmed, confirmation, idempotency_key),
        )

    def _approved(name: str, approval_id: str | None) -> None:
        """An intervals.icu write: the athlete's own agent, or the primary AI coach with
        an approval reference (#118)."""
        from vibesynergy.query import plan_proposals

        plan_proposals.require_approval(engine, name, approval_id, author=current_author() or "mcp")

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_icu_create_event(
        reason: str,
        category: str,
        start_date: str,
        name: str,
        sport: str | None = None,
        description: str | None = None,
        external_id: str | None = None,
        end_date: str | None = None,
        for_week: bool = False,
        tags: list[str] | None = None,
        targets: dict[str, float] | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Add one event to intervals.icu only. A reason is required. Not a bulk upsert.
        It is not in VibeSynergy's plan and never becomes a planned session or a race there:
        plan with vibesynergy_plan_session_set and friends instead.

        targets (TARGET events): time_target (s), load_target, distance_target (m).
        approval_id: required for the primary AI coach ('proposal:<id>' or 'reply:<id>');
        an advisory AI coach cannot use this tool.
        """
        _approved("vibesynergy_icu_create_event", approval_id)
        return _icu(
            lambda client: icu_plan.create_event(
                engine,
                client,
                reason=reason,
                category=category,
                start_date=_date(start_date),
                name=name,
                sport=sport,
                description=description,
                external_id=external_id,
                end_date=_date(end_date) if end_date else None,
                for_week=for_week,
                tags=tags,
                targets=targets,
                author=current_author(),
            )
        )

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_icu_update_event(
        reason: str,
        expected_version: str,
        event_id: str | None = None,
        external_id: str | None = None,
        name: str | None = None,
        description: str | None = None,
        category: str | None = None,
        sport: str | None = None,
        tags: list[str] | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Change one plan event by its id. external_id only finds that id in the cache.

        expected_version is the version from the last read. The write is refused when
        the cached event, or intervals.icu, has moved on. approval_id: required for the
        primary AI coach; an advisory AI coach cannot use this tool.
        """
        _approved("vibesynergy_icu_update_event", approval_id)
        changes = {
            "name": name,
            "description": description,
            "category": category,
            "type": sport,
            "tags": tags,
        }
        return _icu(
            lambda client: icu_plan.update_event(
                engine,
                client,
                reason=reason,
                expected_version=expected_version,
                changes=changes,
                event_id=event_id,
                external_id=external_id,
                author=current_author(),
            )
        )

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_icu_move_event(
        reason: str,
        expected_version: str,
        start_date: str,
        event_id: str | None = None,
        external_id: str | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Move one plan event to another date, by its event id. approval_id: required for
        the primary AI coach; an advisory AI coach cannot use this tool."""
        _approved("vibesynergy_icu_move_event", approval_id)
        return _icu(
            lambda client: icu_plan.move_event(
                engine,
                client,
                reason=reason,
                expected_version=expected_version,
                start_date=_date(start_date),
                event_id=event_id,
                external_id=external_id,
                author=current_author(),
            )
        )

    @tool(ICU_DELETE, "plan.write")
    def vibesynergy_icu_delete_event(
        reason: str,
        expected_version: str,
        event_id: str | None = None,
        external_id: str | None = None,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Delete one plan event by its id, after the version check. A reason is required.
        approval_id: required for the primary AI coach; an advisory AI coach cannot use
        this tool."""
        _approved("vibesynergy_icu_delete_event", approval_id)
        return _icu(
            lambda client: icu_plan.delete_event(
                engine,
                client,
                reason=reason,
                expected_version=expected_version,
                event_id=event_id,
                external_id=external_id,
                author=current_author(),
            )
        )

    @tool(ICU_DELETE, "plan.write")
    def vibesynergy_icu_revert(
        audit_id: int, reason: str, approval_id: str | None = None
    ) -> dict[str, Any]:
        """Undo one plan write. Restores the before snapshot through the API. approval_id:
        required for the primary AI coach; an advisory AI coach cannot use this tool."""
        _approved("vibesynergy_icu_revert", approval_id)
        return _icu(
            lambda client: icu_plan.revert(
                engine, client, audit_id=audit_id, reason=reason, author=current_author()
            )
        )

    @tool(WRITE, "coach.write")
    def vibesynergy_coach_write(
        entry_type: coach_workouts.CoachEntryType,
        summary: str,
        idempotency_key: str,
        for_date: str,
        caveat: str | None = None,
        details: str | None = None,
        evidence_refs: list[str] | None = None,
        valid_until: str | None = None,
        model_id: str | None = None,
        predictions: list[predictions.CoachPredictionWrite] | None = None,
        kb_rules: list[str] | None = None,
        activity_id: str | None = None,
        public_insight: str | None = None,
        workout_name: str | None = None,
        sessions: list[dict[str, str]] | None = None,
        safety: dict[str, Any] | None = None,
        task: str | None = None,
        harness: str | None = None,
        changed_because: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Write a typed AI coach entry. Author comes from the MCP connection, not this call.

        The summary is read by the athlete: write it in the shape of the knowledge-base
        article coach-writing-style.

        Every write is checked against the harness's output contract and REFUSED when it
        misses it (nothing is stored; the error says what to fix, then write again):
        for_date must be the day the entry is about (morning: today; evening: today or
        tomorrow); the summary must fit the task's word limit (morning, evening 70; the
        rest goes in details); and a daily advice (entry_type morning or evening, or task
        injury or checkin) must carry safety.
        safety: {"level": ok|ease|flag|refuse, "colour": green|amber|red, "reasons":
        [1-5 short sentences: what you weighed and why this level], "override_reason":
        one sentence, required when your level is milder than the rules' level}. colour
        follows level: ok=green, ease=amber, flag=amber, refuse=red. The rules' level is
        safety.floor in vibesynergy_coach_prompt(job, include_context=true) and
        safety.level in vibesynergy_today. This is a check of validity, not of approval.
        Role (#118, see connection in vibesynergy_coach_handbook): only the primary AI
        coach's entry (and the athlete's own agent's) is the daily advice. An advisory AI
        coach's morning or evening entry is stored as a second opinion, shown beside the
        advice in the same day thread; where it differs in safety level or a session
        decision, the athlete sees it flagged and the primary AI coach gets it in its next
        run. An advisory AI coach cannot write public_insight.
        idempotency_key: one per author, e.g. morning-2026-11-19-<author> (your author
        suffix is connection.key_suffix). Keys never collide between AI coaches: a key
        another author used is stored for you as <key>-<suffix>.
        task: the harness task this entry belongs to (morning, evening, weekly, monthly,
        block, race, test, thresholds, kb, injury, checkin); its contract then applies.
        harness: the harness.stamp from vibesynergy_coach_prompt, so the entry records which
        harness version it was written under (the result says whether it is current).
        changed_because (#115): one day has one advice thread. When the day the advice is
        for already has a version (day_thread in vibesynergy_coach_prompt(job,
        include_context=true), or advice.versions in vibesynergy_today), yours is the next
        version and must say {"previous": <id of the current version>, "reason": "what
        changes against it and why"}; without it, or citing an older version, the write is
        refused. Not needed for the first version of a day or for a second opinion.

        sessions (morning, evening, weekly): your verdict per planned session, shown as a
        status with one symbol and colour each: [{title, decision, note}], decision one of
        keep, adjust, skip, done, missed, proposal; note at most one short line.

        predictions are optional forecasts scored later from daily values. kb_rules stores
        knowledge-rule ids on the entry. Both can be omitted.
        activity_assessment only: activity_id links the entry to one activity (group id or
        garmin:/strava: id). public_insight is the one or two sentences that may appear in
        the activity's public Strava/Garmin description ("Persoonlijke AI inzicht"); max
        300 characters, one paragraph, no [ ] /* */. Never put health, diary, injury or
        other private details in it. The newest entry with public_insight for an activity
        wins; "" withdraws the line. Published blocks are updated within minutes when
        automatic publication is on. Because this line becomes public, it needs the
        ``publish`` permission; without it, write the entry without public_insight.
        workout_name (with public_insight): a short name for the workout, in the language
        of the public text, about what was actually done. Stored as the workout's name when
        "Give workouts a name automatically" is on, the workout is new and the athlete has
        not changed its name himself; it needs the ``publish`` permission too.
        """
        public = bool(
            (public_insight and public_insight.strip()) or (workout_name and workout_name.strip())
        )
        if public and "publish" not in current_scopes():
            raise ToolError(
                "public_insight and workout_name end up on Strava/Garmin, and this app "
                "isn't allowed to publish. Write the entry without them, or ask the "
                "athlete to allow publishing for this app (Settings → Sharing → Coach apps)."
            )
        day = _date(for_date)
        from vibesynergy.coach_runner import contract as harness_contract
        from vibesynergy.coach_runner import prompts as harness_prompts
        from vibesynergy.coach_runner import registry
        from vibesynergy.mcp import roles

        role = roles.current(engine)
        if role == roles.ADVISORY and public:
            raise roles.RoleError(
                roles.refusal(
                    "vibesynergy_coach_write",
                    role,
                    "with public_insight or workout_name publishes on Strava/Garmin, and an "
                    "advisory AI coach does not publish. Write the entry without them.",
                )
            )

        under = harness_contract.current_run()
        if under:
            # The API runner: the harness knows the task and the day, not the model. The
            # task's contract applies to its report; anything else it writes on the way
            # (an extra note, an activity assessment) is checked as that entry type.
            wanted = registry.BY_ID[under["task"]].contract.entry_type
            task = under["task"] if wanted == entry_type and under["task"] != "insight" else None
        try:
            applies = harness_contract.task_for(entry_type, task)
            floor = _rules_floor(day) if (applies and applies.contract.safety) or safety else None
            # The day thread (#115): a daily advice for a day that already has a version is
            # the next version of it, and must build on that one. A second opinion is not.
            target = harness_contract.advice_target(
                entry_type,
                applies.id if applies else None,
                day,
                under["for_date"] if under else today(),
                safety is not None,
            )
            previous = (
                _thread_previous(target, idempotency_key)
                if target is not None and role != roles.ADVISORY
                else None
            )
            checked = harness_contract.check_write(
                entry_type=entry_type,
                summary=summary,
                for_date=day,
                today=under["for_date"] if under else today(),
                task=task,
                safety=safety,
                floor=floor,
                # Only the athlete's own agent acts on his request; an AI coach on its own
                # (the runner, a scheduled routine of an app) never softens a hard rule.
                autonomous=under is not None or role != roles.OWN,
                previous=previous,
                changed_because=changed_because,
                sessions=sessions,
            )
            # A runner's daily advice is written on the run's own day; the evening's counts
            # for tomorrow (#90), which the harness records as its target.
            if (
                under is not None
                and checked["task"] == under["task"]
                and under.get("target")
                and day != under["for_date"]
            ):
                raise harness_contract.ContractError(
                    f"Refused by the output contract: for_date must be "
                    f"{under['for_date'].isoformat()} for this {under['task']} run"
                )
        except harness_contract.ContractError as exc:
            raise ToolError(str(exc)) from exc
        current = (
            harness_prompts.harness_stamp(settings, checked["task"], engine)
            if checked["task"]
            else None
        )
        stamp = harness_contract.harness_meta(
            task=checked["task"],
            declared=harness,
            current=current,
            floor=floor,
            target=harness_contract.advice_target(
                entry_type, checked["task"], day, today(), checked["safety"] is not None
            ),
            role=role,
        )
        extra: dict[str, Any] = {"harness": stamp}
        if model_id:
            extra["model_id"] = model_id
        if checked["safety"]:
            extra["safety"] = checked["safety"]
        if checked.get("changed_because"):
            extra["changed_because"] = checked["changed_because"]
        if role == roles.ADVISORY:
            # An advisory entry always carries its author in the key, so the primary AI
            # coach's key for the day stays its own (morning-<date>-<author>).
            suffix = "-" + roles.key_suffix(current_author())
            if not idempotency_key.strip().endswith(suffix):
                idempotency_key = idempotency_key.strip() + suffix
        meta = coach_workouts.write_meta(rt, entry_type=entry_type, for_date=day, meta=extra)
        try:
            row = coach_workouts.coach_write(
                engine,
                entry_type=entry_type,
                summary=summary,
                caveat=caveat,
                details=details,
                evidence_refs=evidence_refs,
                idempotency_key=idempotency_key,
                for_date=day,
                valid_until=datetime.fromisoformat(valid_until) if valid_until else None,
                meta=meta,
                predictions=predictions,
                kb_rules=kb_rules,
                activity_id=activity_id,
                public_insight=public_insight,
                sessions=sessions,
                workout_name=workout_name,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        found_meta = row.get("meta")
        stored_meta: dict[str, Any] = found_meta if isinstance(found_meta, dict) else {}
        if stored_meta.get("workout_name") and stored_meta.get("activity_id"):
            from vibesynergy.query import auto_names

            # The AI coach's name for the workout (#188): stored unless the setting is off,
            # the workout is old or the athlete changed its name himself.
            try:
                auto_names.from_insight(rt, stored_meta["activity_id"], stored_meta["workout_name"])
            except Exception:  # the insight is stored; a name is not worth a failed write
                log.exception("storing the AI coach's workout name failed")
        warnings = []
        if checked["task"] and not stamp["follows_current"] and stamp["via"] == "mcp":
            warnings.append(
                "This entry was not written under the current harness "
                f"({current}). Read vibesynergy_coach_prompt(job) first and pass its "
                "harness.stamp as harness."
            )
        if role == roles.ADVISORY and stamp.get("target"):
            warnings.append(
                "Stored as a second opinion: the daily advice is the primary AI coach's. "
                "The athlete sees yours beside it, flagged where it differs."
            )
        if under is None and stamp.get("target") and role != roles.ADVISORY:
            # An MCP coach's daily advice joins the same thread and the same notice as the
            # runner's (#115): one notice per day, linked to this stored version.
            from vibesynergy.query import daily_advice

            try:
                daily_advice.announce(rt, row["id"])
            except Exception:  # the entry is stored; the notice is not worth a failed write
                log.exception("announcing the advice version failed")
        if under is None:
            # An entry written for a coach.due (#643) is a run of that task: logged with the
            # other runs, owner "mcp agent", cost 0.
            from vibesynergy.coach_runner import trigger_inbox

            trigger_inbox.log_mcp_run(
                rt,
                idempotency_key,
                entry_id=row.get("id"),
                entry_type=row.get("entry_type") or entry_type,
                author=current_author(),
            )
        return envelope({**row, "harness": stamp}, warnings=warnings)

    def _thread_previous(target, key: str) -> dict[str, Any] | None:
        from vibesynergy.query import daily_advice

        return daily_advice.previous_version(
            rt, target, key=key.strip() if key else None, author=current_author()
        )

    def _rules_floor(day) -> dict[str, Any] | None:
        """The rules' safety outcome for ``day``, to hold the AI coach's own against. ``None``
        when it cannot be computed: the shape is still checked, the comparison is not."""
        from vibesynergy.query import coach_brief

        try:
            found = coach_brief.today_brief(rt, day)["safety"]
        except Exception:
            return None
        return {
            "level": found.get("level"),
            "rules": found.get("rules") or [],
            # Per sport (#328): the sports a complaint rests, and today's sessions in them.
            "sports": found.get("sports") or {},
            "restricted_sessions": found.get("restricted_sessions") or [],
        }

    @tool(READ, "read")
    def vibesynergy_activity_insights(days: int = 2) -> dict[str, Any]:
        """Activities of the last days (default 2, max 14) with a Strava copy: whether each
        has a public coach insight and its Strava publication state. missing lists the ids
        still without one, for vibesynergy_coach_write(activity_id=..., public_insight=...).
        A workout does not have to be public on Strava or Garmin to get one."""
        from vibesynergy.query import publication_insight

        try:
            return envelope(publication_insight.recent(rt, days=days))
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    @tool(READ, "read")
    def vibesynergy_events(
        since: str | None = None,
        types: list[str] | None = None,
        limit: int = 50,
        wait_s: int = 0,
    ) -> dict[str, Any]:
        """VibeSynergy's events, for AI coaches that poll (VibeSynergy pushes none), oldest
        first: {type, version, id, occurred_at, data}. since is an ISO time (default the
        last 24 hours); pass next_since back to continue. wait_s (0 to 50): with nothing new
        the call stays open that many seconds and returns as soon as an event arrives; call
        again after an empty answer to keep listening. types: coach.due (the trigger inbox:
        a task the built-in coach would start, as {task, reason, due_at, deadline,
        idempotency_key, run_key, for_date, context}; do it with the handbook, write with
        that idempotency_key; recorded once per key, whether or not the API coach runs),
        coach.run_missed (a scheduled report that did not run), activity.ready (new
        merged activities with ids, date, sport and public_insight_missing) and
        activity.published (the athlete made the Strava copy public: one more moment to
        write the public insight, never a condition for it). Events carry
        ids only; read details with vibesynergy_activity and write back with
        vibesynergy_coach_write(activity_id=..., public_insight=...)."""
        from vibesynergy.mcp import identity, roles
        from vibesynergy.query import agent_events
        from vibesynergy.query import chat as chat_q

        client = identity.current_connection().client
        built_in = client == roles.RUNNER_CLIENT  # it runs by itself and never waits
        try:
            found = agent_events.wait(
                rt, since_at=since, types=types, limit=limit, wait_s=0 if built_in else wait_s
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        # "Seen" in the chat (#844): an AI coach that may answer has the athlete's message.
        may_answer = "coach.write" in identity.current_scopes()
        if not built_in and may_answer and roles.current(engine) != roles.ADVISORY:
            chat_q.mark_seen(engine, agent_events.chat_messages(found["events"]), client)
        return envelope(found)

    @tool(READ, "read")
    def vibesynergy_coach_entries(
        period: str | None = None,
        entry_type: str | None = None,
        include_retracted: bool = False,
    ) -> dict[str, Any]:
        """Coach entries from vibesynergy_coach_write for a period (default last_28d).

        A retracted entry (vibesynergy_coach_retract) is left out; include_retracted=true
        lists it too, with retracted: {by, at, reason} (null on the others).

        entry_type limits the list to morning, evening, note, activity_assessment or
        threshold_change. Each entry includes kb_rules and its predictions. A daily advice
        version also has advice_version (#115): {date (the day it is for), version, of,
        status (current, replaced or invalid), current_id, replaced_by} and its
        changed_because, the same thread as the start page and vibesynergy_today, and
        advice_view (#147): the one view every place shows: label (the day it is for,
        "Advice for tomorrow - Sat 21-11-2026"), stamp (when and why this version came,
        "Updated 13:48, after your ride"), state (colour, or done once the day's sessions
        are done), verdict, recovery, notice and push, the same words as the notice.
        Newest first.
        """
        from vibesynergy.query import advice_view, daily_advice

        span = window(period, None, None, "last_28d")
        rows = predictions.coach_entries(
            engine, span, entry_type, include_retracted=include_retracted
        )
        for row in rows:
            if row.get("entry_type") not in daily_advice.ADVICE_ENTRY_TYPES:
                continue
            try:
                row["advice_version"] = daily_advice.version_state(rt, row["id"])
            except LookupError:
                row["advice_version"] = None
            row["changed_because"] = daily_advice.changed_because(row)
            # The one view of the advice (#147): the same label, stamp and colour state as
            # the notice, the push and the Coach page.
            row["advice_view"] = advice_view.view(rt, row)
        return envelope({"entries": rows}, span=span)

    @tool(READ, "read")
    def vibesynergy_prediction_scores(
        period: str | None = None,
        metric: str | None = None,
    ) -> dict[str, Any]:
        """Bias and RMSE of scored predictions, one row per ISO week (default last_90d).

        error is actual minus predicted. bias is the mean error. rmse is the root mean
        square error. Open predictions, still waiting on a daily value, are left out.
        metric must be a daily value VibeSynergy stores.
        """
        span = window(period, None, None, "last_90d")
        data = predictions.prediction_scores(engine, span, metric)
        return envelope(data, span=span, metrics=[metric] if metric else None)

    @tool(WRITE, "plan.propose")
    def vibesynergy_coach_threshold_propose(
        sport: str,
        metric: str,
        value: float,
        unit: str,
        summary: str,
        idempotency_key: str,
        method: str = "estimate",
        activity_id: str | None = None,
        date_set: str | None = None,
        power_source: str | None = None,
    ) -> dict[str, Any]:
        """Propose a new threshold, e.g. after a test or race; nothing changes until the
        athlete takes it over on Training → Zones & thresholds.

        sport: bike, run, swim (or general for resting_hr_baseline / hrv_baseline).
        metric: ftp, threshold_power, lthr, max_hr, threshold_pace, css, vo2max,
        resting_hr_baseline, hrv_baseline. Values in W, bpm, s/km (run pace) or s/100m
        (CSS); m/s and min/km are converted. method: test, race, field, device_auto or
        estimate. activity_id: the test or race (group id or garmin:/strava: id).
        date_set: when it was measured (YYYY-MM-DD, default today). summary is what the
        athlete reads next to the proposal. power_source: for ftp or threshold_power, the
        device or power source it was measured with (watch wrist power, foot pod, chest
        strap, bike power meter); running power from different sources is not comparable.
        Never pushed to Garmin or intervals.icu by itself: the athlete chooses that when
        taking it over.
        """
        from vibesynergy.coach_runner import contract as harness_contract
        from vibesynergy.mcp import roles

        stamp = harness_contract.harness_meta(
            task=None, declared=None, current=None, floor=None, role=roles.current(engine)
        )
        try:
            row = coach_workouts.propose_threshold_change(
                engine,
                sport=sport,
                metric=metric,
                value=value,
                unit=unit,
                summary=summary,
                idempotency_key=idempotency_key,
                method=method,
                activity_id=activity_id,
                date_set=_date(date_set) if date_set else None,
                power_source=power_source,
                meta_extra={"harness": stamp},
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return envelope(row)

    @tool(READ, "read")
    def vibesynergy_thresholds() -> dict[str, Any]:
        """Confirmed thresholds per sport (the values plans must use), their zones (Friel HR,
        power, pace/CSS; running power zones from the KB method's [run_power]), what Garmin
        and intervals.icu hold now with mismatches, measured references (resting HR, HRV,
        VO2max) and open proposals. A power threshold (ftp, threshold_power) carries the
        power_source it was measured with; running power from another source does not fit
        its zones. Proposed values are not in sports.*.values until the athlete takes them
        over."""
        return envelope(thresholds.for_coach(engine, today=today(), parquet=rt.parquet))

    @tool(WRITE, "coach.write")
    def vibesynergy_coach_log(text: str, kind: str = "note") -> dict[str, Any]:
        """Append a note to the coach feed."""
        if kind != "note":
            raise ToolError("vibesynergy_coach_log only accepts kind 'note'")
        from vibesynergy.coach_runner import contract as harness_contract

        try:  # the same contract as vibesynergy_coach_write: a note, within its length
            harness_contract.check_write(
                entry_type="note", summary=text, for_date=today(), today=today()
            )
        except harness_contract.ContractError as exc:
            raise ToolError(str(exc)) from exc
        from vibesynergy.mcp import roles

        stamp = harness_contract.harness_meta(
            task=None, declared=None, current=None, floor=None, role=roles.current(engine)
        )
        row = coach_workouts.coach_write(
            engine,
            entry_type="note",
            summary=text,
            idempotency_key=None,
            for_date=today(),
            meta={"harness": stamp},
        )
        return envelope({"logged": True, "kind": kind, "entry": row})

    @tool(WRITE, "coach.write")
    def vibesynergy_coach_retract(entry_id: int, reason: str) -> dict[str, Any]:
        """Retract an entry you wrote on the coach feed, with a reason (#80).

        For your own mistakes: an entry in the wrong place, a wrong figure, a note that does
        not belong on the feed. Nothing is ever deleted: a retraction is a new row, the entry
        stays in the history (vibesynergy_coach_entries include_retracted=true) struck
        through with who retracted it, when and why. A retracted entry leaves the feed, the
        brief and your context, and does not count as a run of its task, so write a new
        entry if the run still has to be done. You can retract only entries this app wrote
        (not the athlete's, the AI coach inside VibeSynergy's or another app's). Retracting
        the same entry again returns the first retraction. The athlete can undo it.
        """
        from vibesynergy.query import coach_retract

        author = current_author()
        try:
            row = coach_retract.retract(engine, entry_id, reason, author=author, only_author=author)
        except LookupError as exc:
            raise ToolError(f"No entry {entry_id} on the coach feed.") from exc
        except PermissionError as exc:
            raise ToolError(str(exc)) from exc
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return envelope(row)

    @tool(WRITE, "coach.write")
    def vibesynergy_coach_memory_write(
        action: Literal["add", "update", "retire"],
        reason: str,
        item_id: str | None = None,
        kind: Literal["availability", "preference", "commitment", "equipment", "self_report"]
        | None = None,
        text: str | None = None,
        days: list[int] | None = None,
        origin: Literal["user_statement", "coach_inference"] = "user_statement",
    ) -> dict[str, Any]:
        """Keep "what to remember" yourself: add, update or retire one memory item.

        Add an item when the athlete says something durable (injury history, a preference, a
        fixed commitment, equipment) or a pattern repeats; origin=coach_inference for your
        own conclusion. days are weekdays 1 (Monday) to 7. You can change or retire only
        items you wrote (ids from vibesynergy_coach_state with source "coach"); the athlete's own
        items are theirs. reason is one line on why it belongs in memory. Every change is a
        version in Coach → Change log, with a revert.
        """
        try:
            row = coach.memory_write(
                engine,
                action,
                reason=reason,
                actor=current_author() or "mcp",
                item_id=item_id,
                kind=kind,
                text=text,
                days=days,
                origin=origin,
            )
        except (ValueError, coach.Conflict) as exc:
            raise ToolError(str(exc)) from exc
        return envelope(row)

    @tool(WRITE, "coach.write")
    def vibesynergy_model_run_write(
        model_id: str,
        params: dict[str, Any],
        report: str,
        started_at: str | None = None,
        finished_at: str | None = None,
    ) -> dict[str, Any]:
        """Store one personal-model fit: parameters and a markdown report.

        The difference in parameters against the previous run of the same model is
        stored on the row. The author is this connection.
        """
        row = model_run.write_run(
            engine,
            model_id=model_id,
            params=params,
            report=report,
            started_at=started_at,
            finished_at=finished_at,
            timezone=settings.timezone,
        )
        return envelope(row)

    @tool(READ, "read")
    def vibesynergy_model_runs(
        model_id: str,
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        """Runs of one personal model in a period (default all), newest first.

        Each run includes the parameter diff stored against the run before it.
        model_id "ai_coach": the AI coach's cost and cache report instead (default the
        last 30 days): per task and provider the runs, input, cache write and read
        tokens, cost and hit rate, the keep-warm calls with their cost against the cache
        writes they saved, and when the shared cached prefix was written again and why.
        """
        if model_id == AI_COACH_RUNS:
            from vibesynergy.coach_runner import caching

            span = window(period, start, end, "last_30d")
            zone = settings.timezone
            first = datetime.combine(span.start, time(0, 0), tzinfo=ZoneInfo(zone))
            last = datetime.combine(span.end, time(0, 0), tzinfo=ZoneInfo(zone))
            found = caching.report(
                rt, first.astimezone(UTC), (last + timedelta(days=1)).astimezone(UTC)
            )
            return envelope({"model_id": model_id, **found}, span=span)
        span = window(period, start, end, "all")
        rows = model_run.list_runs(
            engine,
            model_id=model_id,
            start=span.start,
            end=span.end,
            timezone=settings.timezone,
        )
        return envelope({"model_id": model_id, "runs": rows}, span=span)

    @tool(WRITE, "diary.write")
    def vibesynergy_activity_set_purpose(id: str, purpose: str | None = None) -> dict[str, Any]:
        """Set session purpose: training, recovery, leisure, coached_by_me, race, test, or
        null (auto). A race or test computes its thresholds as proposals the athlete
        approves (``thresholds``); another purpose withdraws the open ones it gave. Null on
        an automatic race or test mark undoes it for good."""
        from vibesynergy.query import session_purpose, threshold_tests

        try:
            stats = session_purpose.set_override(engine, id, purpose)
            calculated = threshold_tests.follow_purpose(engine, rt.parquet, id)
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return envelope({"activity_id": id, "purpose": purpose, **stats, "thresholds": calculated})

    @tool(READ, "read")
    def vibesynergy_threshold_test(id: str) -> dict[str, Any]:
        """What a marked test or race gives, computed by VibeSynergy (#84): per threshold
        the value and how it was found (``values``), or why there is none (``missing``:
        no power, no laps of the test, same as now). FTP, CSS, LTHR, threshold pace and
        running power threshold (threshold_power, with its power_source) from a test; max
        HR from a test or race. Lengths and factors come from the KB method
        (workout-method). Read only; the proposals themselves are in vibesynergy_thresholds."""
        from vibesynergy.query import threshold_tests

        try:
            found = threshold_tests.evaluate(engine, rt.parquet, id)
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        found["proposals"] = threshold_tests.sources_of(engine, id)
        return envelope(found)

    @tool(READ, "read")
    def vibesynergy_overview() -> dict[str, Any]:
        """What is in the store: sources, the last 7 days of key metrics, sync problems.
        Includes the next race and current plan phase (including taper), when recorded.
        Start here when you do not yet know what data exists."""
        data = views.overview(engine, today())
        warnings = [f"{p['dataset']}: {p['error']}" for p in data["sync_problems"]]
        return envelope(data, warnings=warnings)

    @tool(READ, "read")
    def vibesynergy_catalog(
        query: str | None = None, domain: str | None = None, include_coverage: bool = True
    ) -> dict[str, Any]:
        """Search the metric catalogue: ids, labels, units, domain, default aggregation and
        coverage (first/last date, % of days). Use the ids in other tools."""
        entries = catalog.catalogue(engine, coverage=include_coverage)
        if domain:
            entries = {k: v for k, v in entries.items() if v["domain"] == domain}
        if query:
            q = query.lower()
            entries = {
                k: v for k, v in entries.items() if q in k.lower() or q in v["label"].lower()
            }
        return envelope({"metrics": list(entries.values())})

    @tool(READ, "read.expert")
    def vibesynergy_schema() -> dict[str, Any]:
        """Tables available to vibesynergy_sql, with their columns and units."""
        return envelope({"dialect": "SQLite", "tables": sql.TABLES})

    @tool(READ, "read")
    def vibesynergy_explain(metric: str, date: str) -> dict[str, Any]:
        """Where a daily value came from: the source shown, every source's value, the raw
        record behind each and the best-source rule that chose between them. A metric from
        the night (sleep, HRV, readiness, resting HR) adds `sleep_check`: the automatic
        check of that night (state ok/suspect/incomplete/bad, reasons, the user's choice)
        and whether this value counts for the advice and the baselines.

        metric workout:<template id> (or workout for all; date is then ignored): where the
        workout library's values come from, the knowledge-base article workout-method and
        its version, the values in use and the ones taken from the built-in seed because
        the article lacks them or holds them in the wrong form."""
        if metric == "workout" or metric.startswith("workout:"):
            from vibesynergy.query import workout_method

            try:
                found = workout_method.explain(engine, metric.partition(":")[2] or None)
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
            return envelope(found)
        return envelope(
            views.explain(
                engine,
                metric,
                _date(date),
                rt.settings.best_source,
                best_source.load(rt.settings.data_dir),
                raw=getattr(rt, "raw", None),
                timezone=rt.settings.timezone,
            )
        )
