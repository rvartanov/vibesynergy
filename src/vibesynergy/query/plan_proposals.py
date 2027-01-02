"""Plan changes that need the athlete's yes: proposals and approval references (#118).

A plan write is carried out at once only when it is approved:

- the athlete's own agent (role ``own``): the request is his, so it is approved;
- the primary AI coach with an **approval reference**: ``proposal:<id>`` (a proposal the
  athlete approved) or ``reply:<id>`` (his 'akkoord' reply to a coach entry), not older
  than ``APPROVAL_HOURS``;
- the primary AI coach **adding** a session in a slot that never held one, on a day inside
  the plan horizon (``prefs.horizon_days``, #229), in a plan week that has its (approved)
  note: the standing approval for filling the horizon (``is_horizon_fill``);
- anything else (the primary without a reference, an advisory AI coach always) is stored
  as a **proposal**: the tool call as it came in. The athlete approves or rejects it under
  Waiting for you; approving carries it out, in the proposer's name.

``gate`` is called by every plan tool before it writes. Races and events (#91,
``RACE_TOOLS``) are plan tools too: a request through the athlete's own agent is his own and
writes at once; the AI coach's own race change waits for his yes. So are the athlete's
limits (#332, ``limits.TOOLS``): a limit changes the plan.
"""

from __future__ import annotations

import contextlib
import re
from datetime import UTC, date, timedelta
from typing import Any

from sqlalchemy import Engine, func, or_, select, update

from vibesynergy import i18n
from vibesynergy.core.timeutil import utc_now
from vibesynergy.mcp import roles
from vibesynergy.store.schema import audit_log, coach_reply, plan_proposal

APPROVAL_HOURS = 48
# An AI coach over MCP (no run inside VibeSynergy): how long after its first write an
# approval still covers that change's follow-up writes (#304).
USE_WINDOW = timedelta(hours=1)
OPEN, APPROVED, REJECTED = "open", "approved", "rejected"
PLAN_TOOLS = tuple(tool for tool, policy in roles.WRITE_POLICY.items() if policy == roles.PLAN)

# The athlete's yes in a reply, and what turns it into a no.
_YES = re.compile(
    r"\b(akkoord|goedgekeurd|agree|agreed|approve|approved|go ahead|doe maar|is goed|prima|"
    r"ja|yes|ok|oke|oké|okay)\b",
    re.IGNORECASE,
)
_NO = re.compile(
    r"\b(niet|geen|not|no|nee|\w+n't|dont|cant|cannot|never|nooit|cancel|reject|laat maar"
    r"|(?:iets|wat) anders)\b",
    re.IGNORECASE,
)
# What may stand before the yes in its part of the sentence: "dat is akkoord", "I agree".
_LEAD = re.compile(
    r"\s*(?:(?:dat|that|is|that's|ik|ga|i|lijkt|me|mij|oh|nou|well|helemaal|en|and)\s+)*",
    re.IGNORECASE,
)
# A question, a condition or a "yes, but": no yes yet. "Doe maar" and "pas het maar aan" are.
_DOUBT = re.compile(
    r"\?|\b(but|wait|wacht|eerst|if|als|unless|tenzij|mits|zodra|wanneer"
    r"|when|once|however|maybe|perhaps|misschien|behalve"
    r"|except|twijfel|unsure)\b"
    r"|(?:^|[,.;:!\n]|\b(?:ja|yes|akkoord|goed|prima|ok|oke|oké|okay))\s*\bmaar\b"
    r"|\b(?:ja|yes|ok|oke|oké|okay|prima|akkoord)\W+(?:\w+\W+){0,3}"
    r"(?:later|morgen pas|pas morgen)\b"
    r"|(?:^\W*|\b(?:ja|yes|ok|oke|oké|okay|prima|akkoord)\W+)"
    r"(?:is|kan|mag|zou|can|may)\s+(?:dat|dit|het|that|this|it)\b",
    re.IGNORECASE,
)
APPROVAL_HELP = (
    "approval_id is 'proposal:<id>' (a proposal the athlete approved under Waiting for "
    "you) or 'reply:<id>' (the athlete's 'akkoord' reply to a coach entry), not older than "
    f"{APPROVAL_HOURS} hours. One approval is for one change and its follow-up writes in the "
    "same run (week note, targets, linked workouts); it is not used again later. Without "
    "approval_id the change is stored as a proposal; only "
    "adding a new session in a free slot inside the plan horizon, in a week that has its "
    "note, needs none."
)


class ApprovalError(roles.RoleError):
    """The approval reference does not hold. The message is written for the model."""


def is_yes(text: str) -> bool:
    """An explicit yes that opens a part of the message ('akkoord', 'ja, doe maar', 'yes, move
    it'), without a no, a question or a condition anywhere in it."""
    text = _tidy(text)
    if _NO.search(text) or _DOUBT.search(text):
        return False
    parts = re.split(r"[,.;:!\n]+", text)
    return any(_YES.match(part, _end_of_lead(part)) for part in parts)


def _tidy(text: str | None) -> str:
    """One kind of apostrophe, and a run of blank lines as one line end."""
    return re.sub(r"\s*\n\s*", "\n", (text or "").replace("\u2019", "'").strip())


def _end_of_lead(part: str) -> int:
    """Where the yes should start. The lead may not swallow the "is" of "is goed"."""
    end = _LEAD.match(part).end()  # pyright: ignore[reportOptionalMemberAccess]
    return end - 3 if part[end - 3 : end + 4].lower() == "is goed" else end


def _run_key() -> str | None:
    """The AI coach run this call belongs to, when it runs inside VibeSynergy."""
    from vibesynergy.coach_runner import contract

    run = contract.current_run() or {}
    return f"run:{run['run_id']}" if run.get("run_id") is not None else None


def _use(engine: Engine, reference: str, author: str) -> None:
    """One approval is used by one change (#304): its first write takes it, and the same
    change's COACH-5 follow-up writes (its week note, targets, linked workouts) in the same
    run go with it. A later run, or an AI coach over MCP after ``USE_WINDOW``, may not use
    it again for another change."""
    with engine.begin() as conn:
        use_in(conn, reference, author)


def use_in(conn: Any, reference: str, author: str, *, record: bool = True) -> None:
    """``_use`` in the caller's transaction: the approval is only taken when that
    transaction commits (a concept plan's submit, #382)."""
    run = _run_key()
    now = utc_now()
    first = (
        conn.execute(
            select(audit_log.c.at, audit_log.c.author, audit_log.c.detail)
            .where(audit_log.c.action == "plan.approval.used", audit_log.c.target == reference)
            .order_by(audit_log.c.id)
        )
        .mappings()
        .first()
    )
    if first is None:
        if not record:
            return
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="mcp",
                action="plan.approval.used",
                author=author,
                target=reference,
                detail={"reference": reference, "run": run},
            )
        )
        return
    same = first["author"] == author and (
        (first["detail"] or {}).get("run") == run
        if run is not None
        else (first["detail"] or {}).get("run") is None and now - first["at"] <= USE_WINDOW
    )
    if not same:
        raise ApprovalError(
            f"Refused: the approval in {reference} was already used for another change. "
            "Without approval_id this change is stored as a proposal. Nothing was changed."
        )


def check_approval(
    engine: Engine,
    approval_id: str,
    *,
    author: str = "mcp",
    take: bool = True,
) -> dict[str, Any]:
    """The approval a reference points at, or an ``ApprovalError`` saying what is wrong.
    Using it takes it (``_use``): it cannot be used again later for another change.
    ``take=False`` only checks it (also that it is not used yet); the caller takes it
    with ``use_in`` once its change is really made."""
    text = (approval_id or "").strip()
    kind, _, ident = text.partition(":")
    if kind not in ("proposal", "reply") or not ident.strip().isdigit():
        raise ApprovalError(
            f"Refused: approval_id {approval_id!r} is not a reference. " + APPROVAL_HELP
        )
    number = int(ident)
    oldest = utc_now() - timedelta(hours=APPROVAL_HOURS)
    with engine.connect() as conn:
        if kind == "proposal":
            row = (
                conn.execute(select(plan_proposal).where(plan_proposal.c.id == number))
                .mappings()
                .first()
            )
            if row is None:
                raise ApprovalError(f"Refused: there is no proposal {number}. " + APPROVAL_HELP)
            if row["status"] != APPROVED:
                raise ApprovalError(
                    f"Refused: proposal {number} is {row['status']}, not approved by the athlete. "
                    "Nothing was changed."
                )
            at = row["decided_at"]
        else:
            row = (
                conn.execute(select(coach_reply).where(coach_reply.c.id == number))
                .mappings()
                .first()
            )
            if row is None:
                raise ApprovalError(f"Refused: there is no reply {number}. " + APPROVAL_HELP)
            if row["author"] != "user" or not is_yes(row["text"]):
                raise ApprovalError(
                    f"Refused: reply {number} is not an explicit 'akkoord' from the athlete. "
                    "Nothing was changed. Without approval_id the change is stored as a "
                    "proposal."
                )
            at = row["updated_at"] or row["at"]
    if at is None or at < oldest:
        raise ApprovalError(
            f"Refused: the approval in {text} is older than {APPROVAL_HOURS} hours. An old "
            "approval is no approval: leave approval_id out and the change is stored as a "
            "new proposal."
        )
    reference = f"{kind}:{number}"
    if take:
        _use(engine, reference, author)
    else:
        with engine.connect() as conn:
            use_in(conn, reference, author, record=False)
    return {"kind": kind, "id": number, "at": at.isoformat(), "reference": reference}


# --- carrying a plan change out -----------------------------------------------------------------


def _day(text: Any) -> date:
    try:
        return date.fromisoformat(str(text))
    except ValueError as exc:
        raise ValueError(f"dates look like 2026-09-24, got {text!r}") from exc


# The season-layer fields of a week (#229) that vibesynergy_plan_week_set also takes.
WEEK_SEASON_FIELDS = ("phase", "kind", "hours")

# Races and events (#91): plan tools that need no plan. Tool -> (action, kind it expects).
RACE_TOOLS: dict[str, tuple[str, str | None]] = {
    "vibesynergy_race_add": ("add", "race"),
    "vibesynergy_event_add": ("add", "event"),
    # Change, delete and undo take the id of a race or an event alike.
    "vibesynergy_race_update": ("update", None),
    "vibesynergy_race_delete": ("delete", None),
    "vibesynergy_race_revert": ("revert", None),
    # A race's A/B/C priority (#229): a race change like the others, named by its
    # calendar row (source and source_id).
    "vibesynergy_race_set_priority": ("priority", "race"),
    # The workout of an event: made from steps or a ready workout, or a planned session
    # attached; a second training of one kind on a day gets its own session.
    "vibesynergy_event_workout": ("workout", None),
}


# The plan builder settings (#245): rest days, fixed moments, mobility, core, strength, hours.
SETTINGS_TOOL = "vibesynergy_plan_settings_set"
# The season engine run again from a day on (#643): the replan builder as a tool.
REPLAN_TOOL = "vibesynergy_plan_replan_apply"
# The AI coach's one proposal after a complaint, missed weeks or poor recovery: several sessions
# and weeks together, stored by its replan run (``propose_adjustment``) and never by an AI app.
ADJUST_TOOL = "vibesynergy_revision_tune"
# These change whole weeks, not one session or week (``week_note_follow``, #1002).
WHOLE_WEEKS = frozenset({SETTINGS_TOOL, "vibesynergy_plan_revision_revert"})


def _race_values(arguments: dict[str, Any]) -> dict[str, Any]:
    from vibesynergy.query import race_events

    return {k: v for k, v in arguments.items() if k in race_events.FIELDS or k == "distance_km"}


def _execute_race(
    engine: Engine,
    tool: str,
    arguments: dict[str, Any],
    *,
    author: str,
    reason: str,
    data_dir: Any = None,
) -> dict[str, Any]:
    from vibesynergy.query import race_events

    action, expect = RACE_TOOLS[tool]
    a = arguments
    if action == "add":
        values = _race_values(a)
        if expect == "race":
            values["kind"] = "race"
        elif (values.get("kind") or "race") == "race":
            raise race_events.RaceError(
                f"kind must be one of {', '.join(race_events.EVENT_KINDS)}; "
                "a race is added with vibesynergy_race_add"
            )
        return race_events.add(engine, values, reason=reason, author=author, expect=expect)
    if action == "update":
        return race_events.change(
            engine,
            str(a.get("race_id") or ""),
            _race_values(a),
            reason=reason,
            author=author,
            expect=expect,
            scope=a.get("scope"),
        )
    if action == "workout":
        return _event_workout(engine, a, author=author, data_dir=data_dir)
    if action == "delete":
        return race_events.delete(
            engine,
            str(a.get("race_id") or ""),
            reason=reason,
            author=author,
            expect=expect,
            scope=a.get("scope"),
        )
    if action == "priority":
        from vibesynergy.query import race_priority

        try:
            return race_priority.set_priority(
                engine,
                str(a.get("source") or ""),
                str(a.get("source_id") or ""),
                a.get("priority") or None,
                reason=reason,
                author=author,
            )
        except LookupError as exc:
            raise race_events.RaceError(str(exc)) from exc
    return race_events.revert(engine, int(a.get("audit_id") or 0), reason=reason, author=author)


def _event_workout(
    engine: Engine, a: dict[str, Any], *, author: str, data_dir: Any = None
) -> dict[str, Any]:
    from vibesynergy.query import race_events

    ident = str(a.get("race_id") or "")
    if a.get("session_id"):
        return race_events.attach_workout(engine, ident, str(a["session_id"]))
    name, description, minutes = a.get("name") or "", a.get("description") or "", a.get("minutes")
    sport = a.get("sport")
    template = a.get("template_id")
    if template:
        from vibesynergy.query import (
            own_workouts,
            standing_agreements,
            workout_library,
            workout_method,
        )

        lang = str(a.get("lang")) if a.get("lang") in ("nl", "en") else "nl"
        try:
            if own_workouts.is_own(template):
                ready = own_workouts.render(engine, template, lang)
            else:
                method = standing_agreements.athlete(engine, workout_method.load(engine), data_dir)
                day = (race_events.get(engine, ident) or {}).get("date")
                ready = workout_library.render(template, lang, method, on=day)
        except ValueError as exc:
            raise race_events.RaceError(str(exc)) from exc
        name, description, minutes = name or ready["name"], ready["text"], None
        if ready["sport"] in race_events.SESSION_SPORTS:
            sport = ready["sport"]
    return race_events.make_workout(
        engine,
        ident,
        name=name,
        description=description,
        author=author,
        sport=sport,
        minutes=minutes,
    )


def execute(
    engine: Engine,
    tool: str,
    arguments: dict[str, Any],
    *,
    author: str,
    reason: str,
    data_dir: Any = None,
    rt: Any = None,
) -> dict[str, Any]:
    """Carry out one plan tool call in VibeSynergy's plan. Raises ``ValueError`` with a
    message for whoever asked. ``data_dir``: where the builder settings live (for
    ``vibesynergy_plan_settings_set``). ``rt``: the runtime, for a limit (#332), whose
    plan follows through the revision path, and for the week notes: a call that changes a
    week's sessions or hours and not its note has the AI coach rewrite that note (#788)."""

    def change() -> dict[str, Any]:
        return _execute(
            engine, tool, arguments, author=author, reason=reason, data_dir=data_dir, rt=rt
        )

    if rt is None or tool == REPLAN_TOOL or tool in RACE_TOOLS:
        return change()
    from vibesynergy.query import week_note_follow

    return week_note_follow.carry_out(rt, change, large=tool in WHOLE_WEEKS)


def _execute(
    engine: Engine,
    tool: str,
    arguments: dict[str, Any],
    *,
    author: str,
    reason: str,
    data_dir: Any = None,
    rt: Any = None,
) -> dict[str, Any]:
    from vibesynergy.query import limits, plan_model

    if tool in limits.TOOLS:
        from vibesynergy.core.timeutil import today_in

        # The athlete's own date, not UTC: a limit starts, and its revision begins, on his day.
        zone = getattr(getattr(rt, "settings", None), "timezone", None)
        return limits.execute(
            rt if rt is not None else engine,
            tool,
            arguments,
            author=author,
            today=today_in(zone) if zone else utc_now().date(),
            reason=reason,
        )
    if tool in RACE_TOOLS:
        return _execute_race(
            engine, tool, arguments, author=author, reason=reason, data_dir=data_dir
        )
    if tool == SETTINGS_TOOL:
        from vibesynergy.query import plan_builder, plan_changes

        if data_dir is None:
            raise ValueError("the builder settings are not reachable here")
        # Checked again now (#339): the settings may have changed since it was held.
        stored = plan_builder.chosen_settings(data_dir)
        given = dict(arguments.get("settings") or {})
        if arguments.get("agreement"):  # one change: what he agreed since then stays
            from vibesynergy.query import standing_agreements

            given["agreements"] = standing_agreements.changed(
                engine, stored.get("agreements") or {}, arguments["agreement"], utc_now().date()
            )
        plan_changes.refuse_half(
            engine,
            data_dir,
            utc_now().date(),
            [{"subject": plan_changes.SETTINGS, "settings": given}],
        )
        saved = plan_changes.save_settings(data_dir, given, engine=engine, today=utc_now().date())
        if set(saved["changed"]) <= {"equipment", "agreements"} and saved["changed"] and rt:
            # The season stays, so no replan carries it out (#256): the sessions follow now.
            from vibesynergy.core.timeutil import today_in

            saved["revision"] = plan_changes.follow(
                rt,
                settings=saved["changed"],
                author=author,
                today=today_in(rt.settings.timezone),
                equipment_before=stored.get("equipment") or {},
                agreements_before=stored.get("agreements") or {},
                agreements_after=saved["settings"].get("agreements"),
            )["revision"]
        return saved
    if tool == ADJUST_TOOL:
        return _adjust(engine, arguments, author=author, reason=reason, data_dir=data_dir, rt=rt)
    if tool == REPLAN_TOOL:
        from vibesynergy.query import plan_replan

        data_dir = data_dir or getattr(getattr(rt, "settings", None), "data_dir", None)
        if data_dir is None:
            raise ValueError("the builder settings are not reachable here")
        from vibesynergy.core.timeutil import today_in

        # The athlete's own date, not UTC, as the preview uses: "from today" and "next
        # Monday" are his day around midnight.
        zone = getattr(getattr(rt, "settings", None), "timezone", None)
        done = plan_replan.apply(
            engine,
            data_dir,
            today_in(zone) if zone else utc_now().date(),
            reason=reason,
            author=author,
            from_day=_day(arguments["from_date"]) if arguments.get("from_date") else None,
            request=arguments.get("request"),
            release_agreed=bool(arguments.get("release_agreed")),
            to_day=_day(arguments["to_date"]) if arguments.get("to_date") else None,
            # Only the app's own offer of lighter weeks is the athlete's yes to them.
            lighter=bool(arguments.get("lighter")) and author == _offered_by(),
        )
        if arguments.get("due_key") and rt is not None:
            # The answer to a coach.due of the task replan: logged as the MCP agent's run
            # (no cost) and the pending changes taken, also when the athlete approved it
            # as a proposal, so the built-in AI coach does not replan that batch again.
            from vibesynergy.coach_runner import trigger_inbox

            trigger_inbox.log_mcp_replan(
                rt, str(arguments["due_key"]), revision=done.get("revision"), author=author
            )
        if rt is not None and done.get("stale_notes"):
            # A rebuild leaves notes that describe another week: queue the AI coach's rewrite
            # (#755), like a settings change does for its own revision.
            from vibesynergy.coach_runner import replan

            done["queued"] = replan.queue_stale_notes(
                rt, revision=done.get("revision"), weeks=done["stale_notes"]
            )
        return done
    if plan_model.current_plan_id(engine) is None:
        raise ValueError("there is no plan yet: create one with `vibesynergy plan create`")
    a = arguments
    if tool == "vibesynergy_plan_session_set":
        return plan_model.set_session(
            engine,
            session_id=a.get("session_id"),
            day=_day(a.get("date")),
            name=a.get("name") or "",
            sport=a.get("sport"),
            description=a.get("description") or "",
            reason=reason,
            author=author,
            slot=a.get("slot"),
            template=a.get("template"),
        )
    if tool == "vibesynergy_plan_session_move":
        return plan_model.move_session(
            engine,
            session_id=a.get("session_id") or "",
            day=_day(a.get("date")),
            reason=reason,
            author=author,
        )
    if tool == "vibesynergy_plan_session_skip":
        if a.get("put_back"):
            # Put a skipped session back as it was before the skip (#330).
            return plan_model.put_back_session(
                engine,
                session_id=a.get("session_id") or "",
                reason=reason,
                author=author,
                today=utc_now().date(),
            )
        return plan_model.skip_session(
            engine, session_id=a.get("session_id") or "", reason=reason, author=author
        )
    if tool == "vibesynergy_plan_week_set":
        return plan_model.set_week(
            engine,
            week=int(a["week"]),
            note=a.get("note"),
            targets=a.get("targets"),
            reason=reason,
            author=author,
            **{k: a[k] for k in WEEK_SEASON_FIELDS if k in a},
        )
    if tool == "vibesynergy_plan_revision_revert":
        from vibesynergy.query import (
            equipment_plan,
            plan_revision,
            standing_agreements,
            template_season,
        )

        try:
            done = plan_revision.revert(
                engine,
                int(a.get("revision_id") or 0),
                author=author,
                reason=reason,
                today=utc_now().date(),
            )
            where = data_dir if rt is None else rt.settings.data_dir
            equipment_plan.restore(engine, where, int(a["revision_id"]))
            standing_agreements.restore(engine, where, int(a["revision_id"]))
            template_season.restore(engine, where, int(a["revision_id"]))
            return done
        except LookupError as exc:
            raise ValueError(str(exc)) from exc
    if tool == "vibesynergy_plan_target_set":
        return plan_model.set_target(
            engine,
            week=int(a["week"]),
            sport=a.get("sport") or "",
            time_s=a.get("time_s"),
            distance_m=a.get("distance_m"),
            load=a.get("load"),
            reason=reason,
            author=author,
        )
    raise ValueError(f"{tool} is not a plan tool")


def _session(engine: Engine, session_id: str) -> dict[str, Any]:
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        raise ValueError("there is no plan yet: create one with `vibesynergy plan create`")
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id == session_id
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise ValueError(f"no session {session_id!r} in the plan")
    if row["status"] != "planned":
        raise ValueError(f"session {session_id!r} is {row['status']}, not planned")
    return dict(row)


def _skipped_session(engine: Engine, session_id: str) -> dict[str, Any]:
    """A skipped session that can be put back (#330), or a ``ValueError`` saying why not."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        raise ValueError("there is no plan yet: create one with `vibesynergy plan create`")
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id == session_id
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ValueError(f"no session {session_id!r} in the plan")
        if row["status"] != plan_model.SKIPPED:
            raise ValueError(f"session {session_id!r} is {row['status']}, not skipped")
        _skip, why = plan_model.put_back_check(conn, plan_id, dict(row), utc_now().date())
    if why:
        raise ValueError(plan_model.PUT_BACK_WHY[why])
    return dict(row)


def describe(engine: Engine, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """What a proposal would do, for the athlete: checked as far as it can be without
    writing, so a proposal that can never be carried out is refused when it is made."""
    from vibesynergy.query import (
        garmin_strength,
        limits,
        plan_model,
        race_events,
        sport_types,
        workout_model,
    )

    if tool in limits.TOOLS:  # a limit (#332): needs no plan
        return limits.describe(engine, tool, arguments, utc_now().date())
    if tool == SETTINGS_TOOL:
        from vibesynergy.query import plan_builder

        return {
            "action": "settings",
            "settings": plan_builder.validate(arguments.get("settings") or {}),
        }
    if tool in RACE_TOOLS:
        action, expect = RACE_TOOLS[tool]
        if action == "priority":
            from vibesynergy.query import race_priority

            return race_priority.describe(
                engine,
                str(arguments.get("source") or ""),
                str(arguments.get("source_id") or ""),
                arguments.get("priority") or None,
            )
        values = {
            **_race_values(arguments),
            "race_id": arguments.get("race_id"),
            "scope": arguments.get("scope"),
        }
        if action == "add" and expect == "race":
            values["kind"] = "race"
        if action == "workout":
            values = {"race_id": arguments.get("race_id"), "name": arguments.get("name")}
        if action == "revert":
            values = {"audit_id": arguments.get("audit_id")}
        return race_events.describe(engine, action, values)
    if tool == REPLAN_TOOL:
        from vibesynergy.query import plan_replan

        first = plan_replan.first_day(
            utc_now().date(), _day(arguments["from_date"]) if arguments.get("from_date") else None
        )
        return {
            "action": "replan",
            "date": first.isoformat(),
            "text": "",
            **({"release_agreed": True} if arguments.get("release_agreed") else {}),
            **({"lighter": True} if arguments.get("lighter") else {}),
        }
    if plan_model.current_plan_id(engine) is None:
        raise ValueError("there is no plan yet: create one with `vibesynergy plan create`")
    a = arguments
    if tool == "vibesynergy_plan_session_set":
        day = _day(a.get("date"))
        parsed = workout_model.parse_intervals(a.get("description") or "")
        if parsed.unparsed:
            raise ValueError(f"steps not understood: {parsed.unparsed}")
        garmin_strength.check_description(a.get("description") or "")
        sport_types.normalise(a.get("sport"))  # an unknown sport is refused now (#232)
        if a.get("session_id"):
            before = _session(engine, a["session_id"])
            return {
                "action": "change",
                "name": a.get("name") or before["name"],
                "date": day.isoformat(),
                "from_date": before["date"].isoformat(),
                "sport": a.get("sport") or before["sport"],
                "text": a.get("description") or "",
            }
        return {
            "action": "add",
            "name": a.get("name") or "",
            "date": day.isoformat(),
            "sport": a.get("sport"),
            "text": a.get("description") or "",
        }
    if tool == "vibesynergy_plan_session_move":
        before = _session(engine, a.get("session_id") or "")
        return {
            "action": "move",
            "name": before["name"],
            "sport": before["sport"],
            "from_date": before["date"].isoformat(),
            "date": _day(a.get("date")).isoformat(),
        }
    if tool == "vibesynergy_plan_session_skip" and a.get("put_back"):
        before = _skipped_session(engine, a.get("session_id") or "")
        return {
            "action": "put_back",
            "name": before["name"],
            "sport": before["sport"],
            "date": before["date"].isoformat(),
        }
    if tool == "vibesynergy_plan_session_skip":
        before = _session(engine, a.get("session_id") or "")
        return {
            "action": "skip",
            "name": before["name"],
            "sport": before["sport"],
            "date": before["date"].isoformat(),
        }
    if tool == "vibesynergy_plan_week_set":
        plan_model.week_fields(**{k: a[k] for k in WEEK_SEASON_FIELDS if k in a})
        for values in (a.get("targets") or {}).values():
            plan_model.target_values(values)
        return {
            "action": "week",
            "week": int(a["week"]),
            "text": a.get("note") or "",
            **{k: a[k] for k in WEEK_SEASON_FIELDS if k in a},
            "targets": a.get("targets"),
        }
    if tool == "vibesynergy_plan_revision_revert":
        from vibesynergy.query import plan_revision

        try:
            found = plan_revision.get(engine, int(a.get("revision_id") or 0), full=False)
        except LookupError as exc:
            raise ValueError(str(exc)) from exc
        if found["status"] != plan_revision.APPLIED:
            raise ValueError(f"plan revision {found['id']} is {found['status']}")
        return {"action": "revision_revert", "revision": found["id"], "text": found["reason"]}
    if tool == "vibesynergy_plan_target_set":
        return {
            "action": "target",
            "week": int(a["week"]),
            "sport": a.get("sport"),
            "time_s": a.get("time_s"),
            "distance_m": a.get("distance_m"),
            "load": a.get("load"),
        }
    raise ValueError(f"{tool} is not a plan tool")


# --- proposals -------------------------------------------------------------------------------


def _adjust(
    engine: Engine,
    arguments: dict[str, Any],
    *,
    author: str,
    reason: str,
    data_dir: Any = None,
    rt: Any = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Carry out (or with ``dry_run`` only work out) a proposed adjustment as one plan revision.
    ``ValueError`` when the plan is no longer the one it was made for."""
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import horizon, plan_changes, plan_concepts, plan_model, plan_revision

    zone = getattr(getattr(rt, "settings", None), "timezone", None)
    today = today_in(zone) if zone else utc_now().date()
    language = plan_changes.plan_language(data_dir) if data_dir else "nl"
    read_at = plan_model.version_now(engine, plan_model.current_plan_id(engine))
    sessions, weeks, targets = plan_concepts.parse_items(
        engine,
        sessions=arguments.get("sessions"),
        weeks=arguments.get("weeks"),
        targets=arguments.get("targets"),
        language=language,
        data_dir=data_dir,
    )
    if not (sessions or weeks or targets):
        raise ValueError("a proposal needs at least one session, week or target")
    if not dry_run:
        same_plan = plan_model.current_plan_id(engine) == arguments.get("plan_id")
        if not same_plan or _versions(engine, arguments) != arguments.get("versions"):
            raise ValueError("The plan changed after this proposal was made.")
    end = horizon.window(data_dir, today)[1] if data_dir else today
    return plan_revision.apply(
        engine,
        reason=reason,
        author=author,
        cause=arguments.get("cause") or {"kind": "replan"},
        today=today,
        horizon_end=end,
        weeks=weeks,
        targets=targets,
        sessions=sessions,
        dry_run=dry_run,
        language=language,
        read_at=read_at,
    )


def _versions(engine: Engine, arguments: dict[str, Any]) -> dict[str, int]:
    """The newest version of each week an adjustment touches (its sessions, note, hours and
    targets), by its Monday: a session is only right among the others of its week, so a later
    change there makes the proposal out of date."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_session, plan_target, plan_week

    items = [i for key in ("sessions", "weeks", "targets") for i in arguments.get(key) or []]
    ids = [str(i.get("session_id") or i.get("id")) for i in items]
    days = {_day(i.get("monday") or i["date"]) for i in items if i.get("monday") or i.get("date")}
    plan_id = plan_model.current_plan_id(engine)
    s, w, t = plan_session.c, plan_week.c, plan_target.c
    out: dict[str, int] = {}
    with engine.connect() as conn:
        days |= set(conn.scalars(select(s.date).where(s.plan_id == plan_id, s.id.in_(ids))))
        for monday in {day - timedelta(days=day.weekday()) for day in days}:
            week = select(w.n).where(w.plan_id == plan_id, w.monday == monday).scalar_subquery()
            found = [
                conn.scalar(query)
                for query in (
                    select(func.max(s.version)).where(
                        s.plan_id == plan_id, s.date.between(monday, monday + timedelta(days=6))
                    ),
                    select(func.max(w.version)).where(w.plan_id == plan_id, w.monday == monday),
                    select(func.max(t.version)).where(t.plan_id == plan_id, t.week == week),
                )
            ]
            out[monday.isoformat()] = max((v for v in found if v is not None), default=0)
    return out


def text_fixes(
    engine: Engine,
    sessions: list[dict[str, Any]],
    weeks: list[dict[str, Any]],
    targets: list[dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """The parsed session items when a call changes nothing but words: week notes, and the
    explanation above a session whose day, name, sport, steps, exercises and weights stay the
    same. None when it changes more. The items keep what the session was built from, so a
    better text never makes it a session written by hand."""
    from vibesynergy.query import plan_model, workout_model
    from vibesynergy.store.schema import plan_session

    if targets or not (sessions or weeks) or any(set(w) - {"monday", "note"} for w in weeks):
        return None
    c, plan_id = plan_session.c, plan_model.current_plan_id(engine)
    out = []
    with engine.connect() as conn:
        for item in sessions:
            row = (
                conn.execute(
                    select(plan_session).where(c.plan_id == plan_id, c.id == item.get("id"))
                )
                .mappings()
                .first()
            )
            if item.get("remove") or row is None or row["status"] != "planned":
                return None
            old = workout_model.parse_intervals(plan_model.session_text(dict(row)))
            new = workout_model.parse_intervals(item["description"])
            if (
                any(item[key] != row[key] for key in ("date", "name", "sport"))
                or item.get("slot") not in (None, row["slot"])
                or item.get("template")
                or new.unparsed
                or not (old.steps or old.garmin_block)
                or (old.steps, old.garmin_block) != (new.steps, new.garmin_block)
            ):
                return None
            built = {k: row["workout"][k] for k in ("template", "origin") if k in row["workout"]}
            out.append({**item, "slot": row["slot"], **built})
    return out


def _from_review(arguments: dict[str, Any]) -> bool:
    return (arguments.get("cause") or {}).get("kind") == "plan_review"


def propose_adjustment(
    rt: Any,
    *,
    reason: str,
    cause: dict[str, Any] | None,
    sessions: list[dict[str, Any]] | None,
    weeks: list[dict[str, Any]] | None,
    targets: list[dict[str, Any]] | None,
    author: str,
) -> dict[str, Any]:
    """Store the AI coach's adjustment as one proposal: nothing in the plan changes until the
    athlete approves it. At most one waits: a newer one takes the place of an open one. What the
    plan review found is a matter of its own, beside a proposal after a complaint."""
    from vibesynergy.query import plan_guard, plan_model

    engine, data_dir = rt.engine, rt.settings.data_dir
    arguments: dict[str, Any] = {
        "sessions": sessions or [],
        "weeks": weeks or [],
        "targets": targets or [],
        "cause": cause or {"kind": "replan"},
        "plan_id": plan_model.current_plan_id(engine),
    }
    for again in (True, False):
        read_at = plan_model.version_now(engine, arguments["plan_id"])
        tried = _adjust(
            engine, arguments, author=author, reason=reason, data_dir=data_dir, rt=rt, dry_run=True
        )
        arguments["versions"] = _versions(engine, arguments)
        # The versions are those of the plan the preview shows.
        if plan_model.version_now(engine, arguments["plan_id"]) == read_at:
            break
        if not again:
            raise plan_model.PlanMoved("the plan changed in the meantime: nothing was proposed")
        del arguments["versions"]
    if tried["faults"]:  # it could never be approved, so it takes no other proposal's place
        raise plan_guard.Broken(tried["faults"])
    items = [
        {"what": what, **{k: line.get(k) for k in ("name", "date", "from") if line.get(k)}}
        for week in tried["weeks"]
        for what in ("added", "changed", "moved", "removed")
        for line in week[what]
    ]
    changed_weeks = [
        w["monday"] for w in tried["weeks"] if w["before"] or w["after"] or w["targets"]
    ]
    if not (items or changed_weeks):
        raise ValueError("this changes nothing in the plan")
    summary = {
        "action": "adjust",
        "cause": (cause or {}).get("text") or "",
        "items": items,
        "weeks": changed_weeks,
    }
    with engine.begin() as conn:
        rows = conn.execute(
            select(plan_proposal.c.id, plan_proposal.c.arguments).where(
                plan_proposal.c.status == OPEN,
                plan_proposal.c.author == author,
                plan_proposal.c.tool == ADJUST_TOOL,
            )
        ).all()
        open_now = [r.id for r in rows if _from_review(r.arguments) == _from_review(arguments)]
        ident = conn.execute(
            plan_proposal.insert()
            .values(
                created_at=utc_now(),
                author=author,
                author_name=None,
                role=roles.PRIMARY,
                tool=ADJUST_TOOL,
                arguments=arguments,
                reason=reason.strip(),
                summary=summary,
                status=OPEN,
            )
            .returning(plan_proposal.c.id)
        ).scalar_one()
        for old in open_now:
            _decide(conn, old, REJECTED, {"replaced_by": ident})
    return {**(get(engine, ident) or {}), "flags": tried["flags"]}


def _row(row: Any) -> dict[str, Any]:
    data = dict(row)
    for key in ("created_at", "decided_at"):
        data[key] = data[key].isoformat() if data.get(key) else None
    return data


def resolved(
    engine: Engine, tool: str, arguments: dict[str, Any], *, skipped: bool = False
) -> dict[str, Any]:
    """The call without empty values, and a new session that lands on a stored one (same day
    and slot) named as that session: shown, judged and undone as the change it really is.
    ``skipped``: also one that was skipped, which a new session puts back."""
    from vibesynergy.query import plan_model

    out = {k: v for k, v in arguments.items() if v is not None}
    if tool != "vibesynergy_plan_session_set" or out.get("session_id"):
        return out
    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return out
    ident, status = plan_model.place(
        engine, plan_id, _day(out.get("date")), out.get("slot"), out.get("sport")
    )
    if status == "planned" or (skipped and status is not None):
        out["session_id"] = ident
    return out


SESSION_CALLS = frozenset(
    {
        "vibesynergy_plan_session_set",
        "vibesynergy_plan_session_move",
        "vibesynergy_plan_session_skip",
    }
)
WEEK_CALLS = frozenset({"vibesynergy_plan_week_set", "vibesynergy_plan_target_set"})


def _seen(engine: Engine, tool: str, arguments: dict[str, Any]) -> list[Any] | None:
    """What a proposal about one session or week would replace, as it is now: a yes later is
    a yes to that. By content, not by version, so a weight that is filled in again does not
    count. A week's note is left out: the AI coach writes it again after every change of its
    week. ``None``: nothing to compare."""
    from vibesynergy.query import plan_model, strength_fill
    from vibesynergy.store.schema import plan_session, plan_target, plan_week

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None or tool not in SESSION_CALLS | WEEK_CALLS:
        return None
    with engine.connect() as conn:
        if tool in SESSION_CALLS:
            if not arguments.get("session_id"):
                return None
            row = (
                conn.execute(
                    select(plan_session).where(plan_session.c.id == str(arguments["session_id"]))
                )
                .mappings()
                .first()
            )
            if row is None:
                return []
            text = strength_fill.unfilled(dict(row))
            return [row["date"].isoformat(), row["name"], row["sport"], row["status"], text]
        week = int(arguments.get("week") or 0)
        if tool == "vibesynergy_plan_target_set":
            sports = {str(arguments.get("sport") or "").strip().lower()}
        else:
            sports = {str(s).strip().lower() for s in arguments.get("targets") or {}}
        season = [k for k in WEEK_SEASON_FIELDS if k in arguments]
        w, t = plan_week.c, plan_target.c
        row = (
            conn.execute(select(plan_week).where(w.plan_id == plan_id, w.n == week))
            .mappings()
            .first()
        )
        targets = conn.execute(
            select(t.sport, t.time_s, t.distance_m, t.load)
            .where(t.plan_id == plan_id, t.week == week, t.sport.in_(sports))
            .order_by(t.sport)
        ).all()
        return [[row[k] if row else None for k in season], [list(found) for found in targets]]


def propose(
    engine: Engine,
    *,
    tool: str,
    arguments: dict[str, Any],
    reason: str,
    author: str,
    author_name: str | None,
    role: str,
) -> dict[str, Any]:
    """Store one plan tool call as a proposal. The same open proposal by the same author is
    returned, not stored twice (a retry, or a routine that runs again)."""
    if tool not in PLAN_TOOLS:
        raise ValueError(f"{tool} is not a plan tool")
    if not (reason or "").strip():
        raise ValueError("a reason is required")
    if tool == REPLAN_TOOL and arguments.get("lighter"):
        # The weeks that give the goal up are offered by the app alone, from what was done
        # (``template_season.offer_lighter``): nobody else proposes them.
        raise ValueError("lighter is not for a proposal: the app offers those weeks itself")
    if tool == SETTINGS_TOOL and arguments.get(_next_block()):
        raise ValueError("next_block is not for a proposal: the app offers the next block itself")
    arguments = resolved(engine, tool, arguments)
    summary = describe(engine, tool, arguments)
    seen = _seen(engine, tool, arguments)
    if seen is not None:
        summary = {**summary, "seen": seen}
    with engine.begin() as conn:
        for row in conn.execute(
            select(plan_proposal).where(
                plan_proposal.c.status == OPEN,
                plan_proposal.c.author == author,
                plan_proposal.c.tool == tool,
            )
        ).mappings():
            if row["arguments"] == arguments:
                if row["summary"].get("seen") != seen:  # asked again, about the plan of now
                    conn.execute(
                        update(plan_proposal)
                        .where(plan_proposal.c.id == row["id"], plan_proposal.c.status == OPEN)
                        .values(summary=summary)
                    )
                return _row({**row, "summary": summary})
        ident = conn.execute(
            plan_proposal.insert()
            .values(
                created_at=utc_now(),
                author=author,
                author_name=(author_name or "").strip() or None,
                role=role,
                tool=tool,
                arguments=arguments,
                reason=reason.strip(),
                summary=summary,
                status=OPEN,
            )
            .returning(plan_proposal.c.id)
        ).scalar_one()
        row = (
            conn.execute(select(plan_proposal).where(plan_proposal.c.id == ident)).mappings().one()
        )
        return _row(row)


def is_horizon_fill(
    engine: Engine,
    tool: str,
    arguments: dict[str, Any],
    horizon: tuple[date, date] | None = None,
) -> bool:
    """The standing approval (the athlete's decision of 19-11-2026): the primary AI coach
    may **add** a session where there was none, within a week whose note is approved,
    without a separate approval (filling the horizon, the morning run's last horizon day).

    True only for ``vibesynergy_plan_session_set`` without ``session_id``, when the day is
    inside ``horizon`` (its first and last day: today and the plan horizon setting,
    ``horizon.window``; without one there is no standing approval), the slot it would fill
    (that day and slot, or that day and sport) never held a session (a skipped one counts:
    putting it back is a change) and the plan week of that day has a note. A week note is
    written by the athlete or with his approval, so a note that is there is approved. A day
    beyond the horizon is season planning, never a fill (#229). Changing, moving or skipping
    a session, a week note and a target are never a fill."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_week

    if tool != "vibesynergy_plan_session_set" or arguments.get("session_id"):
        return False
    if horizon is None:
        return False
    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return False
    try:
        day = _day(arguments.get("date"))
    except ValueError:
        return False
    if not horizon[0] <= day <= horizon[1]:
        return False
    if resolved(engine, tool, arguments, skipped=True).get("session_id"):
        return False
    monday = day - timedelta(days=day.weekday())
    with engine.connect() as conn:
        note = conn.execute(
            select(plan_week.c.note).where(
                plan_week.c.plan_id == plan_id, plan_week.c.monday == monday
            )
        ).scalar()
    return bool((note or "").strip())


def gate(
    engine: Engine,
    tool: str,
    arguments: dict[str, Any],
    *,
    reason: str,
    approval_id: str | None,
    author: str,
    author_name: str | None = None,
    horizon: tuple[date, date] | None = None,
    requested: bool = False,
) -> dict[str, Any] | None:
    """Before a plan tool writes: ``None`` when the write is approved and goes ahead, else
    the stored proposal (nothing changed in the plan). A reference that does not hold is
    refused (``ApprovalError``), never silently turned into a proposal. ``horizon`` is the
    plan horizon's first and last day (``horizon.window``), for the standing approval.
    ``requested``: the athlete asked for this change himself (a builder setting, race or
    event, #245; the request is checked by the tool): the primary AI coach carries it out
    at once, his request being his yes. An advisory AI coach still proposes."""
    from vibesynergy.query import limits

    role = roles.current(engine)
    if role == roles.OWN:
        return None
    if role == roles.PRIMARY and tool in limits.TOOLS:
        return None  # a limit (#332): the primary AI coach writes it, named in its history
    if role == roles.PRIMARY and requested and (tool in RACE_TOOLS or tool == SETTINGS_TOOL):
        return None
    if (
        role == roles.PRIMARY
        and requested
        and tool == REPLAN_TOOL
        and arguments.get("release_agreed")
    ):
        # The athlete asked to have his agreed weeks adapted (#731): his request is his yes,
        # as for a setting. A replan without that stays a proposal.
        return None
    if role == roles.PRIMARY and (approval_id or "").strip():
        check_approval(engine, approval_id or "", author=author)
        return None
    if role == roles.PRIMARY and is_horizon_fill(engine, tool, arguments, horizon):
        return None  # the standing approval: a new session in a free slot of an approved week
    found = propose(
        engine,
        tool=tool,
        arguments=arguments,
        reason=reason,
        author=author,
        author_name=author_name,
        role=role,
    )
    return waiting(found, role)


def proposal_link(proposal_id: int) -> str:
    """The portal path to one proposal under Waiting for you (#319): the athlete signs in
    as always and approves it there. Never a link that approves by itself."""
    return f"#/inbox?proposal={proposal_id}"


def waiting(found: dict[str, Any], role: str) -> dict[str, Any]:
    """What a plan tool returns when its change is stored as a proposal (#319): ``status``
    ``waiting``, the proposal id and the portal path to it, so the app can tell the athlete
    where to approve it."""
    return {
        "status": "waiting",
        "proposal_id": found["id"],
        "link": proposal_link(found["id"]),
        "proposal": found,
        "written": False,
        "note": (
            f"Stored as proposal {found['id']}: nothing changed in the plan. The athlete "
            "approves or rejects it under Waiting for you; when approved, VibeSynergy carries "
            "it out itself. Do not write it again. Say in your entry that you proposed it."
            + (
                " An advisory AI coach's plan changes are always proposals."
                if role == roles.ADVISORY
                else " " + APPROVAL_HELP
            )
        ),
    }


def pending(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_proposal).where(plan_proposal.c.status == OPEN).order_by(plan_proposal.c.id)
        ).mappings()
        return [_row(r) for r in rows]


def get(engine: Engine, proposal_id: int) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_proposal).where(plan_proposal.c.id == proposal_id))
            .mappings()
            .first()
        )
    return _row(row) if row else None


def close(conn: Any, proposal_id: int, result: dict[str, Any], actor: str) -> None:
    """Close an open proposal that can no longer be carried out, by the same route as a
    decision of the athlete: decided, with its log entry, and ``result`` says why (``text``)."""
    _decide(conn, proposal_id, REJECTED, result, actor)


def _decide(
    conn: Any, proposal_id: int, status: str, result: dict[str, Any] | None, actor: str = "portal"
) -> None:
    now, why = utc_now(), (result or {}).get("text")
    conn.execute(
        update(plan_proposal)
        .where(plan_proposal.c.id == proposal_id)
        .values(status=status, decided_at=now, result=result)
    )
    conn.execute(
        audit_log.insert().values(
            at=now,
            actor=actor,
            action=f"plan.proposal.{status}",
            target=f"plan_proposal:{proposal_id}",
            detail={"id": proposal_id, **({"why": why} if why else {})},
        )
    )


def _offered_by() -> str:
    from vibesynergy.query import template_season

    return template_season.OFFERED_BY


def _next_block() -> str:
    from vibesynergy.query import plan_next_block

    return plan_next_block.NEXT


CLAIM_LAPSES = timedelta(minutes=15)


def claimed(decided_at: Any) -> bool:
    """Whether an open proposal is being decided at this moment (``_claim``): its claim is
    there and has not lapsed."""
    if decided_at is None:
        return False
    if decided_at.tzinfo is None:  # as SQLite hands a stored moment back
        decided_at = decided_at.replace(tzinfo=UTC)
    return decided_at >= utc_now() - CLAIM_LAPSES


def _claim(engine: Engine, proposal_id: int) -> dict[str, Any]:
    """The open proposal, taken for one decision: approving and rejecting at the same moment
    cannot both go ahead. ``decided_at`` on an open row is the claim; one that a stopped
    process left behind lapses."""
    found = get(engine, proposal_id)
    if found is None:
        raise ValueError("No proposal with that id.")
    now, c = utc_now(), plan_proposal.c
    with engine.begin() as conn:
        taken = conn.execute(
            update(plan_proposal)
            .where(c.id == proposal_id, c.status == OPEN)
            .where(or_(c.decided_at.is_(None), c.decided_at < now - CLAIM_LAPSES))
            .values(decided_at=now)
        ).rowcount
    if taken != 1:
        raise ValueError("This proposal is already handled.")
    return found


def approve(rt: Any, proposal_id: int) -> dict[str, Any]:
    """The athlete's yes: carry the proposal out, in the proposer's name, and mark it
    approved. When it can no longer be carried out (the session is gone, the plan changed)
    it stays open and the error says why."""
    found = _claim(rt.engine, proposal_id)
    try:
        return _approve(rt, found)
    except BaseException:
        c = plan_proposal.c
        with rt.engine.begin() as conn:
            conn.execute(
                update(plan_proposal)
                .where(c.id == proposal_id, c.status == OPEN)
                .values(decided_at=None)
            )
        raise


def _approve(rt: Any, found: dict[str, Any]) -> dict[str, Any]:
    from vibesynergy.query import plan_model

    engine, proposal_id = rt.engine, found["id"]
    data_dir = getattr(getattr(rt, "settings", None), "data_dir", None)
    from vibesynergy.query import plan_changes

    tool, arguments = found["tool"], found["arguments"]
    plan_id = plan_model.current_plan_id(engine)
    # The version the checks below read: a change by someone else after it is never lost.
    version = plan_model.version_now(engine, plan_id)
    # A new session for a free slot where one came since, or a session or week that is no
    # longer what he was asked about: approving it now would replace that.
    seen = (found["summary"] or {}).get("seen")
    if resolved(engine, tool, arguments) != arguments or (
        seen is not None and seen != _seen(engine, tool, arguments)
    ):
        raise ValueError("The plan changed after this proposal was made.")
    if tool == REPLAN_TOOL and arguments.get("lighter") and found["author"] == _offered_by():
        from vibesynergy.query import template_season

        if not template_season.offered_for(engine, arguments):
            raise i18n.Refusal(
                "These lighter weeks were made for another plan, so they do not fit this one. "
                "Your plan stays as it is; you can reject this proposal."
            )
    guarded = plan_id is not None and tool in SESSION_CALLS | WEEK_CALLS
    language = plan_changes.plan_language(data_dir) if data_dir else "nl"
    approved = i18n.translator(language)("approved by the athlete, proposal {id}", id=proposal_id)
    reason = f"{found['reason']} ({approved})"
    if arguments.get(_next_block()) and found["author"] == _offered_by():
        from vibesynergy.query import plan_next_block

        made = plan_next_block.accept(rt, arguments, found["summary"] or {}, reason)
        with engine.begin() as conn:
            _decide(conn, proposal_id, APPROVED, made)
        return get(engine, proposal_id) or found
    try:
        with plan_model.checked_at(version) if guarded else contextlib.nullcontext():
            out = execute(
                engine,
                tool,
                arguments,
                author=found["author"],
                reason=reason,
                data_dir=data_dir,
                rt=rt,
            )
    except plan_model.PlanMoved as exc:
        raise ValueError("The plan changed just now. Look at it and try again.") from exc
    with engine.begin() as conn:
        _decide(conn, proposal_id, APPROVED, {"version": out.get("version")})
    jobs = getattr(rt, "jobs", None)
    if jobs is not None:
        plan_model.mirror_soon(jobs)
    return get(engine, proposal_id) or found


def reject(engine: Engine, proposal_id: int) -> dict[str, Any]:
    found = _claim(engine, proposal_id)
    with engine.begin() as conn:
        _decide(conn, proposal_id, REJECTED, None)
    if found["tool"] == ADJUST_TOOL:
        from vibesynergy.core.timeutil import user_today
        from vibesynergy.query import plan_panel, plan_review

        # He wants it as it is: the next review leaves these findings alone.
        for item in (found["arguments"].get("cause") or {}).get("items") or []:
            for finding in item.get("findings") or []:
                for task in (plan_review.TASK, plan_panel.TASK):
                    with contextlib.suppress(LookupError):  # not of this review, or gone
                        plan_review.ignore(engine, user_today(), finding["ref"], task)
    return get(engine, proposal_id) or found
