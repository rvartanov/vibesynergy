"""Plan changes the athlete agreed to in the chat with an AI app (#319).

An AI coach over MCP (role ``primary`` or ``advisory``) stores its plan changes as
proposals the athlete approves under Waiting for you (``plan_proposals.gate``). When the
athlete already agreed to the change in the chat, that second step only costs time. So:

- **Per app, off by default**, the athlete may switch on "May apply plan changes I agreed
  to in the chat" (Settings → Sharing → Coach apps; ``set_enabled``, audited). No MCP tool
  can switch it: only the athlete in the portal.
- With it on, a plan tool call that carries ``athlete_confirmed: true`` and the athlete's
  words of agreement (``confirmation``, at most ``CONFIRMATION_LIMIT`` characters) is
  applied at once instead of becoming a proposal: **one call is one change, applied once**
  (``idempotency_key`` per author; a replay returns the first result and changes nothing,
  the same key for another change is refused, see #304).
- Only the plan's own small changes (``CHAT_TOOLS``): a session set, moved, skipped or put
  back, a week note and a weekly target, and the athlete's limits (``LIMIT_TOOLS``, #332:
  added, changed or ended; undone with the plan revision it caused). Never the builder
  settings, thresholds, races, the knowledge base, a whole revision or anything in Garmin
  itself. The one exception is a concept plan the app built with the athlete (#382): its
  submit applies as one revision with undo when this setting is on and the athlete's yes
  is given (``vibesynergy_plan_concept_submit``).
- **Safety first** (``blockers``): a change the checks hold back is still a proposal, with
  the reason returned: a day outside the plan horizon or in the past, the season layer of a
  week (phase, kind, hours), a higher weekly target, a session on a day whose safety floor
  rules it out (illness, a complaint that restricts the sport, a hard session on a day
  without hard training), a running plan revision, and words that do not read as a yes.
- **Visible and undoable**: the plan version and the coach feed's "Plan change" carry the
  app's name, "agreed in chat" and the athlete's words (``meta.chat``); Waiting for you
  lists it as a notice with **Undo** (``undo``), which runs the stored inverse call.

The app's statement that the athlete agreed is no proof by itself: the setting is the
athlete's own standing choice for that one app, and every change stays visible with undo.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import nullcontext
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select, update
from sqlalchemy.exc import IntegrityError

from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import (
    audit_log,
    coach_app_setting,
    coach_decision_log,
    plan_chat_change,
    plan_session,
    plan_target,
    plan_week,
)

TARGET_KEYS = ("time_s", "distance_m", "load")
CHAT_TOOLS = (
    "vibesynergy_plan_session_set",
    "vibesynergy_plan_session_move",
    "vibesynergy_plan_session_skip",
    "vibesynergy_plan_week_set",
    "vibesynergy_plan_target_set",
)
# A limit (#332): its own words, so only the yes is checked; its undo is the revision's.
LIMIT_TOOLS = (
    "vibesynergy_limit_add",
    "vibesynergy_limit_change",
    "vibesynergy_limit_end",
)
REVERT_TOOL = "vibesynergy_plan_revision_revert"
CONFIRMATION_LIMIT = 200
KEY_LIMIT = 120
NOTICE_DAYS = 7  # applied changes listed under Waiting for you (with Undo)
APPLYING, APPLIED, UNDOING, UNDONE = "applying", "applied", "undoing", "undone"
CHAT = "chat"  # ``kind``: agreed in a chat
# Stored earlier only: a change the AI coach made by itself in full AI mode, a mode that no
# longer exists (#844). Such a change stays in the history, with its undo.
BY_ITSELF = "full_ai"
SETTING_LABEL = "May apply plan changes I agreed to in the chat"

# Why a change stays a proposal: one line each, written for the model (and the athlete).
HELD = {
    "setting_off": "this app may not apply changes the athlete agreed to in the chat: he can "
    f"switch on '{SETTING_LABEL}' for it in Settings → Sharing → Coach apps",
    "tool": "only a session set, moved, skipped or put back, a week note, a weekly target and "
    "a limit can be applied from a chat; this change waits for the athlete",
    "not_yes": "the athlete's words do not read as an explicit yes",
    "season": "a week's phase, kind or hours is season planning",
    "past": "the day is in the past",
    "done": "the session has already been completed",
    "beyond_horizon": "the day is beyond the plan horizon (season planning)",
    "target_up": "a higher weekly target is a larger change",
    "refuse": "the safety rules say rest or very easy on that day",
    "flag": "the safety rules say no hard training on that day",
    "safety_unknown": "the safety rules for that day could not be checked",
    "revision": "a plan revision is running",
}

# The built-in chat (#382) applies what the athlete asks there as his own request. Of the
# codes above only these are about whether the change can be made at all; they refuse it,
# with the reason. ``not_yes``, ``setting_off`` and ``tool`` do not apply there, and a
# week's phase, kind or hours (``season``) he asks for applies too, as a finding.
# A day beyond the plan horizon is his to change here too: his whole plan is.
VALIDITY = ("past", "done", "revision")
# These are coaching signals: in the chat they never refuse. They go back to the AI coach
# as findings with the applied change, so it weighs them with the athlete (code computes
# signals, the AI coaches).
FINDINGS = {
    "season": "a week's phase, kind or hours is season planning: say what it means for the "
    "block and the weeks around it",
    "target_up": "the new weekly target asks more than the one before",
    "refuse": "the safety rules say rest or very easy on that day",
    "flag": "the safety rules say no hard training on that day",
    "safety_unknown": "the safety rules for that day could not be checked",
}


# For the coach handbook (``approval.chat_agreement``): how an AI app uses this.
HANDBOOK = (
    "When the athlete allowed your app in Settings ('May apply plan changes I agreed to in "
    "the chat'), a session set, moved, skipped or put back, a week note and a weekly target "
    "he explicitly agreed to in the chat apply at once. Ask him first about this one change; "
    "after his explicit yes send the plan tool with athlete_confirmed=true, confirmation "
    f"(his own words of agreement, at most {CONFIRMATION_LIMIT} characters) and your own "
    "idempotency_key. One yes covers one change, once. The answer is status applied "
    "(change_id, undo: tell him he can undo it) or status waiting (proposal_id, link, "
    "held_because: the setting is off, no clear yes, season planning, a past day, a higher "
    "target, the day's safety rules or a running revision). Races, builder settings, "
    "thresholds, the knowledge base and undoing a revision are never applied from a chat."
)


class ChatError(ValueError):
    """A call that cannot be handled as asked. The message is written for the model."""


# --- the setting -----------------------------------------------------------------------------


def enabled(engine: Engine, client: str) -> bool:
    with engine.connect() as conn:
        value = conn.execute(
            select(coach_app_setting.c.chat_apply).where(coach_app_setting.c.client_id == client)
        ).scalar()
    return bool(value)


def all_enabled(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(coach_app_setting.c.client_id).where(coach_app_setting.c.chat_apply.is_(True))
        ).all()
    return {r.client_id for r in rows}


def set_enabled(engine: Engine, client: str, on: bool, *, actor: str = "portal") -> bool:
    """Switch the setting for one app (the athlete, in the portal). Audited."""
    client = (client or "").strip()
    if not client:
        raise ValueError("a connection id is required")
    from vibesynergy.mcp import roles

    if client == roles.RUNNER_CLIENT:
        raise ValueError("The AI coach inside VibeSynergy does not chat; this is for apps.")
    now = utc_now()
    with engine.begin() as conn:
        before = conn.execute(
            select(coach_app_setting.c.chat_apply).where(coach_app_setting.c.client_id == client)
        ).first()
        if before is None:
            conn.execute(
                coach_app_setting.insert().values(
                    client_id=client, chat_apply=bool(on), updated_at=now
                )
            )
        else:
            conn.execute(
                update(coach_app_setting)
                .where(coach_app_setting.c.client_id == client)
                .values(chat_apply=bool(on), updated_at=now)
            )
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor=actor,
                action="coach.chat_apply.set",
                client_id=client,
                detail={
                    "client_id": client,
                    "chat_apply": bool(on),
                    "before": bool(before[0]) if before else False,
                },
            )
        )
    return bool(on)


def app_name(engine: Engine, client: str, fallback: str | None = None) -> str:
    """The name the athlete gave the app (or its own), for the change log."""
    from vibesynergy.api import oauth

    if client.startswith("pat:"):
        for row in oauth.list_personal_access_tokens(engine):
            if f"pat:{row['id']}" == client:
                return row.get("display_name") or row.get("name") or client
    else:
        for row in oauth.list_clients(engine):
            if row["client_id"] == client:
                return row.get("display_name") or row.get("name") or client
    return (fallback or "").strip() or client


# --- the call ----------------------------------------------------------------------------------


def clean_confirmation(text: Any) -> str:
    words = " ".join(str(text or "").split())
    if not words:
        raise ChatError(
            "Refused: athlete_confirmed needs confirmation, the athlete's own words of "
            "agreement from the chat (for example 'ja, doe maar'). Nothing was changed."
        )
    if len(words) > CONFIRMATION_LIMIT:
        raise ChatError(
            f"Refused: confirmation is at most {CONFIRMATION_LIMIT} characters: quote the "
            "athlete's words of agreement, not the conversation. Nothing was changed."
        )
    return words


def key_for(tool: str, arguments: dict[str, Any], given: str | None, today: date) -> str:
    """The idempotency key: the app's own, else one from the call itself and the day, so
    the same call sent twice the same day applies once."""
    text = (given or "").strip()
    if text:
        if len(text) > KEY_LIMIT:
            raise ChatError(f"idempotency_key is at most {KEY_LIMIT} characters")
        return text
    digest = hashlib.sha256(
        json.dumps([tool, arguments], sort_keys=True, default=str).encode()
    ).hexdigest()[:24]
    return f"auto-{today.isoformat()}-{digest}"


def _day(text: Any) -> date | None:
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        return None


def _session(conn: Any, session_id: str) -> dict[str, Any] | None:
    row = (
        conn.execute(select(plan_session).where(plan_session.c.id == session_id)).mappings().first()
    )
    return dict(row) if row else None


def _monday(conn: Any, plan_id: str, week: int) -> date | None:
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan

    found = plan_model._week_monday(conn, plan_id, week)
    if found is not None:
        return found
    start = conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
    if start is None:
        return None
    return start - timedelta(days=start.weekday()) + timedelta(weeks=week - 1)


def _target(conn: Any, plan_id: str, week: int, sport: str) -> dict[str, Any]:
    row = conn.execute(
        select(plan_target.c.time_s, plan_target.c.distance_m, plan_target.c.load).where(
            plan_target.c.plan_id == plan_id,
            plan_target.c.week == week,
            plan_target.c.sport == sport,
        )
    ).first()
    if row is None:
        return {"time_s": None, "distance_m": None, "load": None}
    return {"time_s": row.time_s, "distance_m": row.distance_m, "load": row.load}


def _higher(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """A target that asks more than before: a value up, or one where there was none."""
    for key in ("time_s", "distance_m", "load"):
        new = after.get(key)
        if new is None:
            continue
        old = before.get(key)
        if old is None or float(new) > float(old):
            return True
    return False


def _floor_blocker(rt: Any, day: date, name: str, sport: str | None, text: str) -> str | None:
    """The safety floor of that day against one session that is added or kept: ``refuse``
    rules every session out, ``flag`` a hard one (``safety_floor``, the same rules as the
    daily advice). A floor that cannot be read holds the change back too."""
    from vibesynergy.query import daily_coach, safety_floor

    try:
        floor = daily_coach.current_safety(rt, day)
        level = safety_floor.sport_level(floor, sport)
    except Exception:  # the floor must be known before a change applies by itself
        return "safety_unknown"
    if level == "refuse":
        return "refuse"
    if level == "flag" and safety_floor.title_band(f"{name} {text}") == "hard":
        return "flag"
    return None


SEASON_FIELDS = ("phase", "kind", "hours")  # of a week: what a rebuild of the season writes


def _asked(conn: Any, plan_id: str) -> list[tuple[int, str, dict[str, Any]]]:
    """The changes to this plan the athlete asked for or agreed to in a chat, still applied:
    (plan version, tool, arguments), oldest first."""
    rows = conn.execute(
        select(
            plan_chat_change.c.version,
            plan_chat_change.c.tool,
            plan_chat_change.c.arguments,
            plan_chat_change.c.undo,
        )
        .where(
            plan_chat_change.c.kind == CHAT,
            plan_chat_change.c.status == APPLIED,
            plan_chat_change.c.version.is_not(None),
        )
        .order_by(plan_chat_change.c.version, plan_chat_change.c.id)
    ).all()
    return [
        (r.version, r.tool, r.arguments or {})
        for r in rows
        if (r.undo or {}).get("plan_id") == plan_id
    ]


def asked_versions(conn: Any, plan_id: str) -> set[int]:
    """The plan versions of what he asked for in a chat. A rebuild of the season keeps what
    they wrote (``plan_builder.agreements``). A week's note alone holds nothing: a rebuild
    never writes notes."""
    return {
        version
        for version, tool, args in _asked(conn, plan_id)
        if tool != "vibesynergy_plan_week_set"
        or any(args.get(k) for k in (*SEASON_FIELDS, "targets"))
    }


def by_itself_versions(conn: Any, plan_id: str) -> set[int]:
    """The plan versions the AI coach made by itself in full AI mode (``BY_ITSELF``): none of
    them is an agreement of the athlete."""
    from vibesynergy.store.schema import plan_revision

    rows = conn.execute(
        select(plan_chat_change.c.version, plan_chat_change.c.undo).where(
            plan_chat_change.c.kind == BY_ITSELF, plan_chat_change.c.version.is_not(None)
        )
    ).all()
    whole = conn.execute(
        select(plan_revision.c.version, plan_revision.c.cause).where(
            plan_revision.c.plan_id == plan_id
        )
    ).all()
    return {r.version for r in rows if (r.undo or {}).get("plan_id") == plan_id} | {
        r.version for r in whole if (r.cause or {}).get(BY_ITSELF)
    }


def asked_weeks(conn: Any, plan_id: str) -> set[int]:
    """The weeks (their number) whose phase, kind and hours still are what he asked for,
    also when only the note was written since."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import plan_week

    asked: dict[int, dict[str, Any]] = {}
    for _, tool, args in _asked(conn, plan_id):
        given = {k: args[k] for k in SEASON_FIELDS if args.get(k)}
        if tool == "vibesynergy_plan_week_set" and given:
            fields = plan_model.week_fields(**given)
            asked.setdefault(int(args["week"]), {}).update(
                {k: fields[k] for k in given if k in fields}
            )
    rows = conn.execute(select(plan_week).where(plan_week.c.plan_id == plan_id)).mappings()
    return {
        r["n"] for r in rows if r["n"] in asked and all(r[k] == v for k, v in asked[r["n"]].items())
    }


def removed_targets(conn: Any, plan_id: str) -> set[tuple[int, str]]:
    """The weekly targets (week, sport) he had taken away in a chat and did not set again
    there: no row is left that could carry his agreement."""
    from vibesynergy.query import plan_model

    last: dict[tuple[int, str], bool] = {}
    for _, tool, args in _asked(conn, plan_id):
        if tool == "vibesynergy_plan_target_set":
            given = {args.get("sport"): args}
        elif tool == "vibesynergy_plan_week_set":
            given = args.get("targets") or {}
        else:
            continue
        for sport, values in given.items():
            empty = not any((values or {}).get(k) for k in plan_model.TARGET_FIELDS)
            last[(int(args["week"]), str(sport or "").strip().lower())] = empty
    return {key for key, empty in last.items() if empty}


def asked_sessions(conn: Any, plan_id: str) -> set[str]:
    """The sessions that still are as he asked in a chat (moved there, skipped, this template
    on this day), also when their text was written again since: new training values, a limit
    or equipment give such a session a new version, but it stays his."""
    from vibesynergy.store.schema import plan_session, plan_version

    changes = _asked(conn, plan_id)
    if not changes:
        return set()
    summaries = dict(
        conn.execute(
            select(plan_version.c.n, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id,
                plan_version.c.n.in_({version for version, _, _ in changes}),
            )
        ).all()
    )
    asked: dict[str, tuple[str, dict[str, Any]]] = {}  # the last one per session
    for version, tool, args in changes:
        said = summaries.get(version)
        said = said if isinstance(said, dict) else {}
        ident = said.get("session") or said.get("skip") or said.get("put_back")
        ident = ident or (said.get("move") or [None])[0]
        if ident:
            asked[ident] = (tool, args)
    out = set()
    for s in conn.execute(
        select(plan_session).where(
            plan_session.c.plan_id == plan_id, plan_session.c.id.in_(list(asked))
        )
    ).mappings():
        tool, args = asked[s["id"]]
        if tool == "vibesynergy_plan_session_skip":
            fits = (s["status"] == "skipped") != bool(args.get("put_back"))
        else:
            fits = s["status"] == "planned" and s["date"].isoformat() == args.get("date")
            if fits and tool == "vibesynergy_plan_session_set":
                stamp = (s["workout"] or {}).get("template")
                stamp = stamp if isinstance(stamp, dict) else {}
                fits = bool(args.get("template_id")) and stamp.get("id") == args["template_id"]
        if fits:
            out.add(s["id"])
    return out


def blockers(
    rt: Any,
    tool: str,
    arguments: dict[str, Any],
    *,
    confirmation: str,
    today: date,
    horizon: tuple[date, date],
    revision_running: bool = False,
) -> list[str]:
    """Why this change may not apply by itself (``HELD`` codes); empty when it may."""
    from vibesynergy.query import plan_model, plan_proposals

    if tool in LIMIT_TOOLS:
        return [] if plan_proposals.is_yes(confirmation) else ["not_yes"]
    if tool not in CHAT_TOOLS:
        return ["tool"]
    out: list[str] = []
    if not plan_proposals.is_yes(confirmation):
        out.append("not_yes")
    if revision_running:
        out.append("revision")
    first, last = horizon
    plan_id = plan_model.current_plan_id(rt.engine)
    if plan_id is None:
        return out  # the tool itself says there is no plan
    a = arguments

    def day_check(day: date | None) -> None:
        if day is None:
            return
        if day < first:
            out.append("past")
        elif day > last:
            out.append("beyond_horizon")

    with rt.engine.connect() as conn:
        if tool in ("vibesynergy_plan_week_set", "vibesynergy_plan_target_set"):
            if tool == "vibesynergy_plan_week_set" and any(
                k in a for k in plan_proposals.WEEK_SEASON_FIELDS
            ):
                out.append("season")
            monday = _monday(conn, plan_id, int(a.get("week") or 0))
            if monday is not None:
                if monday + timedelta(days=6) < first:
                    out.append("past")
                elif monday > last:
                    out.append("beyond_horizon")
            goals: dict[str, Any] = {}
            if tool == "vibesynergy_plan_target_set":
                goals[str(a.get("sport") or "").strip().lower()] = {
                    k: a.get(k) for k in ("time_s", "distance_m", "load")
                }
            else:
                goals = {
                    str(k).strip().lower(): v or {} for k, v in (a.get("targets") or {}).items()
                }
            for sport, values in goals.items():
                before = _target(conn, plan_id, int(a.get("week") or 0), sport)
                if _higher(before, values):
                    out.append("target_up")
                    break
            return list(dict.fromkeys(out))
        before = _session(conn, str(a.get("session_id") or "")) if a.get("session_id") else None
    if before is not None and before["date"] == today:
        from vibesynergy.core.timeutil import Window
        from vibesynergy.query import plan as plan_q

        calendar = plan_q.plan(rt.engine, Window(today, today), today, include_sync_status=False)
        if any(
            item.get("session_id") == before["id"]
            and (item.get("done_by") or item.get("status") in ("done", "changed"))
            for item in calendar["items"]
        ):
            out.append("done")
    if tool == "vibesynergy_plan_session_skip" and not a.get("put_back"):
        if before is not None:
            day_check(before["date"])
        return list(dict.fromkeys(out))  # less load is never unsafe
    if tool == "vibesynergy_plan_session_skip":  # put back
        if before is not None:
            day_check(before["date"])
            found = _floor_blocker(
                rt, before["date"], before["name"], before["sport"], plan_model.session_text(before)
            )
            if found:
                out.append(found)
        return list(dict.fromkeys(out))
    if tool == "vibesynergy_plan_session_move":
        day = _day(a.get("date"))
        if before is not None:
            day_check(before["date"])
        day_check(day)
        if before is not None and day is not None:
            found = _floor_blocker(
                rt, day, before["name"], before["sport"], plan_model.session_text(before)
            )
            if found:
                out.append(found)
        return list(dict.fromkeys(out))
    # vibesynergy_plan_session_set: a new session or a changed one.
    day = _day(a.get("date"))
    if before is not None:
        day_check(before["date"])
    day_check(day)
    if day is not None:
        found = _floor_blocker(
            rt,
            day,
            a.get("name") or (before or {}).get("name") or "",
            a.get("sport") or (before or {}).get("sport"),
            a.get("description") or "",
        )
        if found:
            out.append(found)
    return list(dict.fromkeys(out))


def held_text(codes: list[str]) -> str:
    return "; ".join(HELD[c] for c in codes if c in HELD)


# --- undo --------------------------------------------------------------------------------------


def inverse(engine: Engine, tool: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
    """The call that puts back what ``tool`` is about to change, read before it runs.
    A new session's inverse needs its id, so ``complete`` fills it in afterwards."""
    from vibesynergy.query import plan_model, strength_fill

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return None
    a = arguments
    with engine.connect() as conn:
        if tool == "vibesynergy_plan_session_set":
            if not a.get("session_id"):
                return {"tool": "vibesynergy_plan_session_skip", "arguments": {}}
            before = _session(conn, a["session_id"])
            if before is None:
                return None
            args: dict[str, Any] = {
                "session_id": before["id"],
                "date": before["date"].isoformat(),
                "name": before["name"],
                "sport": before["sport"] or "",  # empty: cleared again (``plan_model.kept``)
                "slot": before["slot"] or "",
                "description": strength_fill.unfilled(before),
            }
            made = (before.get("workout") or {}).get("template")
            if made:
                args["template"] = made
            return {"tool": tool, "arguments": args}
        if tool == "vibesynergy_plan_session_move":
            before = _session(conn, str(a.get("session_id") or ""))
            if before is None:
                return None
            return {
                "tool": tool,
                "arguments": {"session_id": before["id"], "date": before["date"].isoformat()},
            }
        if tool == "vibesynergy_plan_session_skip":
            args = {"session_id": a.get("session_id")}
            if not a.get("put_back"):
                args["put_back"] = True
            return {"tool": tool, "arguments": args}
        week = int(a.get("week") or 0)
        if tool == "vibesynergy_plan_target_set":
            sport = str(a.get("sport") or "").strip().lower()
            return {
                "tool": tool,
                "arguments": {"week": week, "sport": sport, **_target(conn, plan_id, week, sport)},
            }
        if tool == "vibesynergy_plan_week_set":
            note = conn.execute(
                select(plan_week.c.note).where(
                    plan_week.c.plan_id == plan_id, plan_week.c.n == week
                )
            ).scalar()
            args = {"week": week}
            if a.get("note") is not None:
                args["note"] = note or ""
            if any(k in a for k in ("phase", "kind", "hours")):
                # A week's season fields (asked for in the built-in chat, #382): back to
                # what they were; None clears one that was empty.
                row = conn.execute(
                    select(plan_week.c.phase, plan_week.c.kind, plan_week.c.hours).where(
                        plan_week.c.plan_id == plan_id, plan_week.c.n == week
                    )
                ).first()
                for key in ("phase", "kind", "hours"):
                    if key in a:
                        args[key] = getattr(row, key) if row is not None else None
            if a.get("targets"):
                args["targets"] = {
                    str(s).strip().lower(): _target(conn, plan_id, week, str(s).strip().lower())
                    for s in a["targets"]
                }
            return {"tool": tool, "arguments": args}
    return None


def _undo_check(conn: Any, row: dict[str, Any], plan_id: str | None) -> str | None:
    """Why the change cannot be undone now, or ``None``: the item must still be as the
    change left it (no later change to it)."""
    if row["status"] != APPLIED:
        return "This change is already undone." if row["status"] == UNDONE else "Not applied."
    undo = row.get("undo") or {}
    args = undo.get("arguments") or {}
    tool = undo.get("tool")
    if not tool:
        return "This change has no undo."
    if undo.get("plan_id") and undo["plan_id"] != plan_id:
        return "The plan was replaced since; this change cannot be undone any more."
    if tool == REVERT_TOOL:
        return None  # a limit's revision: the revert itself keeps what changed since
    if tool.startswith("vibesynergy_plan_session_"):
        found = _session(conn, str(args.get("session_id") or ""))
        if found is None or found["version"] != row["version"]:
            return "The session changed again since; change it back in the plan instead."
        return None
    if plan_id:
        version = conn.execute(
            select(plan_week.c.version).where(
                plan_week.c.plan_id == plan_id, plan_week.c.n == int(args.get("week") or 0)
            )
        ).scalar()
        if tool == "vibesynergy_plan_week_set" and version not in (None, row["version"]):
            return "The week changed again since; change it back in the plan instead."
        if tool == "vibesynergy_plan_week_set":
            # As the plan stores them: the call may have said "Ride".
            asked = {
                str(k).strip().lower(): v or {}
                for k, v in ((row.get("arguments") or {}).get("targets") or {}).items()
            }
            for sport in args.get("targets") or {}:
                now = conn.execute(
                    select(plan_target.c.version).where(
                        plan_target.c.plan_id == plan_id,
                        plan_target.c.week == int(args.get("week") or 0),
                        plan_target.c.sport == sport,
                    )
                ).scalar()
                given = asked.get(sport) or {}
                removed = all(given.get(k) is None for k in TARGET_KEYS)
                if (now is None) != removed or (now is not None and now != row["version"]):
                    return "The target changed again since; change it back in the plan instead."
        if tool == "vibesynergy_plan_target_set":
            found = conn.execute(
                select(plan_target.c.version).where(
                    plan_target.c.plan_id == plan_id,
                    plan_target.c.week == int(args.get("week") or 0),
                    plan_target.c.sport == str(args.get("sport") or ""),
                )
            ).scalar()
            removed = all((row.get("arguments") or {}).get(k) is None for k in TARGET_KEYS)
            if (found is None) != removed or (found is not None and found != row["version"]):
                return "The target changed again since; change it back in the plan instead."
    return None


def _view(row: Any, why_not: str | None = None) -> dict[str, Any]:
    data = dict(row)
    for key in ("created_at", "undone_at"):
        data[key] = data[key].isoformat() if data.get(key) else None
    data["undo_available"] = data["status"] == APPLIED and why_not is None
    if why_not:
        data["undo_why"] = why_not
    data["link"] = f"#/inbox?change={data['id']}"
    return data


def _plan_id(engine: Engine) -> str | None:
    from vibesynergy.query import plan_model

    return plan_model.current_plan_id(engine)


def get(engine: Engine, change_id: int) -> dict[str, Any] | None:
    plan_id = _plan_id(engine)
    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_chat_change).where(plan_chat_change.c.id == change_id))
            .mappings()
            .first()
        )
        if row is None:
            return None
        why = _undo_check(conn, dict(row), plan_id) if row["status"] == APPLIED else None
        return _view(row, why)


def recent(engine: Engine, today: date, days: int = NOTICE_DAYS) -> list[dict[str, Any]]:
    """The changes applied from a chat in the last ``days``, newest first (Waiting for you)."""
    from datetime import UTC, datetime

    since = datetime.combine(today - timedelta(days=days), datetime.min.time(), UTC)
    plan_id = _plan_id(engine)
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_chat_change)
            .where(plan_chat_change.c.status.in_((APPLIED, UNDONE)))
            .where(plan_chat_change.c.created_at >= since)
            .order_by(plan_chat_change.c.id.desc())
        ).mappings()
        return [
            _view(r, _undo_check(conn, dict(r), plan_id) if r["status"] == APPLIED else None)
            for r in rows
        ]


def undo(rt: Any, change_id: int, *, author: str = "user") -> dict[str, Any]:
    """Undo one change applied from a chat: its stored inverse call, carried out as the
    athlete (a new plan version, a "Plan change" on the coach feed)."""
    from vibesynergy.query import plan_model, plan_proposals

    engine = rt.engine
    plan_id = _plan_id(engine)
    # The version the check below reads: a change by someone else after it is never lost.
    seen = plan_model.version_now(engine, plan_id)
    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_chat_change).where(plan_chat_change.c.id == change_id))
            .mappings()
            .first()
        )
        if row is None:
            raise ValueError("No such change.")
        why = _undo_check(conn, dict(row), plan_id)
    if why:
        raise ValueError(why)
    with engine.begin() as conn:  # claim it: a second undo at the same time finds it taken
        claimed = conn.execute(
            update(plan_chat_change)
            .where(plan_chat_change.c.id == change_id, plan_chat_change.c.status == APPLIED)
            .values(status=UNDOING)
        ).rowcount
    if claimed != 1:
        raise ValueError("This change is already undone.")
    undo_call = row["undo"]
    who = row["author_name"] or row["author"]
    try:
        with plan_model.checked_at(seen) if plan_id else nullcontext():
            out = plan_proposals.execute(
                engine,
                undo_call["tool"],
                undo_call["arguments"],
                author=author,
                reason=(
                    f"Undo of the change agreed in chat with {who}"
                    if row["kind"] == CHAT
                    else f"Undo of the change {who} made in full AI mode"
                ),
                data_dir=rt.settings.data_dir,
            )
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(
                update(plan_chat_change)
                .where(plan_chat_change.c.id == change_id)
                .values(status=APPLIED)
            )
        if isinstance(exc, plan_model.PlanMoved):
            raise ValueError("The plan changed just now. Look at it and try again.") from exc
        raise
    with engine.begin() as conn:
        conn.execute(
            update(plan_chat_change)
            .where(plan_chat_change.c.id == change_id)
            .values(status=UNDONE, undone_at=utc_now(), undo_version=out.get("version"))
        )
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="portal" if author == "user" else "mcp",
                action="plan.chat_change.undo",
                target=f"plan_chat_change:{change_id}",
                detail={"id": change_id, "version": out.get("version")},
            )
        )
    jobs = getattr(rt, "jobs", None)
    if jobs is not None:
        plan_model.mirror_soon(jobs)
    return get(engine, change_id) or {}


# --- applying ----------------------------------------------------------------------------------


def _existing(engine: Engine, author: str, key: str) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = (
            conn.execute(
                select(plan_chat_change).where(
                    plan_chat_change.c.author == author,
                    plan_chat_change.c.idempotency_key == key,
                )
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def replay(engine: Engine, author: str, key: str, tool: str, arguments: dict[str, Any]):
    """The change this key already made (a replay: nothing happens again), or ``None``.
    The same key for a different change is refused (#304: one yes, one change)."""
    found = _existing(engine, author, key)
    if found is None:
        return None
    # An "add" that landed on a stored session is kept with its id (``plan_proposals.resolved``).
    sent = {"session_id": found["arguments"].get("session_id"), **arguments}
    if found["tool"] != tool or {"session_id": None, **found["arguments"]} != sent:
        raise ChatError(
            f"Refused: idempotency_key {key!r} was already used for another change "
            f"(change {found['id']}). One agreement covers one change: ask the athlete about "
            "this one and send it with a new key. Nothing was changed."
        )
    if found["status"] == APPLYING:
        raise ChatError("This change is being applied right now: do not send it again.")
    return found


def apply(
    rt: Any,
    *,
    tool: str,
    arguments: dict[str, Any],
    reason: str,
    confirmation: str,
    key: str,
    author: str,
    app: str,
) -> dict[str, Any]:
    """Carry out one chat-agreed change, once. The caller checked the setting and the
    ``blockers``. Returns the stored change."""
    from vibesynergy.query import plan_model, plan_proposals

    engine = rt.engine
    limit = tool in LIMIT_TOOLS
    if tool not in CHAT_TOOLS and not limit:
        # Never a builder setting, a race or a whole revision: those wait for the athlete.
        raise ChatError(HELD["tool"])
    if not (reason or "").strip():
        raise ChatError("a reason is required")
    summary = plan_proposals.describe(engine, tool, arguments)
    back = None if limit else inverse(engine, tool, arguments)
    try:
        with engine.begin() as conn:
            ident = conn.execute(
                plan_chat_change.insert()
                .values(
                    created_at=utc_now(),
                    kind=CHAT,
                    author=author,
                    author_name=app,
                    tool=tool,
                    arguments=arguments,
                    reason=reason.strip(),
                    confirmation=confirmation,
                    idempotency_key=key,
                    status=APPLYING,
                    summary=summary,
                    undo=back,
                )
                .returning(plan_chat_change.c.id)
            ).scalar_one()
    except IntegrityError:
        found = replay(engine, author, key, tool, arguments)
        if found is None:
            raise
        return {**found, "replay": True}
    words = f"{reason.strip()} (agreed in chat with {app}: “{confirmation}”)"
    note = {"app": app, "confirmation": confirmation, "change_id": ident}
    try:
        out = plan_proposals.execute(engine, tool, arguments, author=author, reason=words, rt=rt)
    except Exception:
        with engine.begin() as conn:  # nothing applied: the key may be used again
            conn.execute(plan_chat_change.delete().where(plan_chat_change.c.id == ident))
        raise
    version = out.get("version")
    if limit:
        # A limit's "version" is the plan revision it caused: its undo reverts that
        # revision, which also takes the limit back (limits.undo_revision).
        if version:
            back = {"tool": REVERT_TOOL, "arguments": {"revision_id": int(version)}}
        version = None
    if (
        back is not None
        and tool == "vibesynergy_plan_session_set"
        and not arguments.get("session_id")
    ):
        back = {**back, "arguments": {"session_id": out.get("session_id")}}
    if back is not None:
        back = {**back, "plan_id": plan_model.current_plan_id(engine)}
    with engine.begin() as conn:
        conn.execute(
            update(plan_chat_change)
            .where(plan_chat_change.c.id == ident)
            .values(status=APPLIED, version=version, undo=back)
        )
        # The coach feed's "Plan change" for this version says on whose word it was made.
        for entry in conn.execute(
            select(coach_decision_log.c.id, coach_decision_log.c.meta).where(
                coach_decision_log.c.entry_type == "plan_change",
                coach_decision_log.c.plan_version_id == str(version),
            )
        ):
            conn.execute(
                update(coach_decision_log)
                .where(coach_decision_log.c.id == entry.id)
                .values(meta={**(entry.meta or {}), "chat": note})
            )
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="mcp",
                action="plan.chat_change.apply",
                client_id=author.removeprefix("client:"),
                author=author,
                target=f"plan_chat_change:{ident}",
                detail={"id": ident, "tool": tool, "version": version},
            )
        )
    jobs = getattr(rt, "jobs", None)
    if jobs is not None:
        plan_model.mirror_soon(jobs)
    found = _existing(engine, author, key) or {}
    return {**found, "result": out}
