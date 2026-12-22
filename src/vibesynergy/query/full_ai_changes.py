"""Full AI mode (#844), step 4: what the AI coach may change in the plan by itself.

Only the **holder** of an active full AI mode is concerned (``holds``); every other
connection keeps the rules it had. The setting is read again on every call, so switching the
mode off, or taking the role away, also stops a run that is under way.

Two sides, both decided here by code and never by what the AI coach says about them:

- **More room** (``blockers``): a change to a session or week inside the plan horizon applies
  at once when it fits the level (``days`` or ``plan``) and none of the ``HELD`` reasons
  applies. It is stored like a change agreed in a chat (``chat_approval.apply``, ``kind``
  ``full_ai``), so it has the same log, notice and Undo. Anything else stays a proposal.
- **Less room** (``refusal``, ``request``, ``agreement``): an AI coach that wakes up by itself
  has no athlete in the session, so what always stays with the athlete needs a message he
  really wrote in VibeSynergy, or his tap. The words an app passes along are not enough.

**What counts as the athlete's own**: a session or week he set, edited or approved by itself.
A whole season or revision he applied in one go is the starting point the AI coach works
from, not an agreement about each session in it (the same line as ``agreements(release=True)``).
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.mcp import identity, roles
from vibesynergy.query import chat_approval, plan_changes, plan_proposals
from vibesynergy.store.schema import (
    plan_chat_change,
    plan_proposal,
    plan_session,
    plan_target,
    plan_version,
    plan_week,
)

ASK, DAYS, PLAN = "ask", "days", "plan"
KIND = "full_ai"
SESSION_TOOLS = (
    "vibesynergy_plan_session_set",
    "vibesynergy_plan_session_move",
    "vibesynergy_plan_session_skip",
)
WEEK, TARGET = "vibesynergy_plan_week_set", "vibesynergy_plan_target_set"
WEEK_TOOLS = (WEEK, TARGET)
# The holder may add a limit by itself (the careful side); loosening or ending one is the
# athlete's.
LIMITS_OF_ATHLETE = ("vibesynergy_limit_change", "vibesynergy_limit_end")
SLACK_S = 300  # a week's sessions are rounded to 5 minutes, so its target is met within that

# Why a change waits for the athlete: written for the model.
HELD = {
    "level": "the athlete chose that you ask first for this kind of change",
    "athlete": "the athlete set, edited or approved this himself",
    "undone": "the athlete undid a change like this before: only make it when he asks",
    "rejected": "the athlete turned this proposal down before",
    "race": "the athlete has a race that day",
    "rest_day": "the athlete does not train on that day",
    "limit": "a limit of the athlete pauses this sport on that day",
    "over_target": "it would take the week above its target for this sport",
    "no_target": "the week has no target for this sport to stay within",
    "hours": "it would take the week above the hours the athlete has",
    "hours_unknown": "it cannot be checked against the hours the athlete has",
}
# Tools whose effect others see, that delete, or that start paid runs (section 3).
REFUSED = {
    "vibesynergy_activity_publish": "publishing is the athlete's own choice",
    "vibesynergy_activity_unpublish": "taking something offline is the athlete's own choice",
    "vibesynergy_media_delete": "deleting is the athlete's own choice",
    "vibesynergy_harness_run": "a paid run is started by the athlete or the schedule",
}
# His own words in the chat are enough here, so these open while his newest message there
# waits for its answer, and close again with that answer.
WHILE_ASKED = {
    "vibesynergy_activity_set_texts": "his public texts are his own",
    "vibesynergy_activity_restore_text": "his public texts are his own",
}


def spec(rt: Any) -> dict[str, Any]:
    from vibesynergy.coach_runner import settings as runner_settings

    return runner_settings.load(rt).full_ai


def holds(rt: Any) -> dict[str, Any] | None:
    """The setting when the connection of this call holds an active full AI mode, else None.
    The built-in chat's turn is the athlete's own request (role own), so it never does."""
    if roles.current(rt.engine) != roles.PRIMARY:
        return None
    found = spec(rt)
    client = identity.current_connection().client
    return found if found["active"] and found["holder"] == client else None


# --- less room: what stays with the athlete ----------------------------------------------------


def refusal(rt: Any, tool: str, arguments: dict[str, Any]) -> str | None:
    """Why the holder may not call this tool at all, or None."""
    why, asked = REFUSED.get(tool), WHILE_ASKED.get(tool)
    if tool == "vibesynergy_log_injury" and _text(arguments.get("status")) == "resolved":
        asked = "only the athlete says that a complaint is over"
    if tool == "vibesynergy_media_update" and _text(arguments.get("visibility")) not in (
        "",
        "private",
    ):
        why = "showing a photo or video to others is the athlete's own choice"
    if (why is None and asked is None) or holds(rt) is None:
        return None
    if why is None and _asking(rt):
        return None
    why = why or f"{asked}, and no message of his in the chat waits for an answer"
    return (
        f"Refused in full AI mode: {why}. Nothing was changed. Tell him in the chat where he "
        "can do it in VibeSynergy."
    )


def _asking(rt: Any) -> bool:
    """A recent message of the athlete in the main chat waits for its answer right now."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import chat

    found = chat.unanswered(rt.engine)
    oldest = utc_now() - timedelta(hours=plan_proposals.APPROVAL_HOURS)
    return found is not None and found["created_at"] >= oldest


def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def _message(rt: Any, ref: Any) -> dict[str, Any]:
    """The athlete's own recent message behind ``ref`` (comment, reply or chat), not used
    for another change yet; else a ``ValueError`` for the model."""
    from vibesynergy.query import plan_concepts

    text = "".join(str(ref or "").split())
    problem = plan_concepts.request_usable(rt.engine, text)
    found = None if problem else plan_concepts.request_message(rt.engine, text)
    if found is None:
        raise plan_changes.ChangeError(
            "Refused in full AI mode: the athlete's own message must be named, as chat:<id>, "
            "reply:<id> or comment:<id>, at most 48 hours old and not used for another change "
            f"({problem}). Nothing was changed. Without it the change is stored as a proposal."
        )
    return found


def request(rt: Any, requested_by_athlete: bool, request_ref: str | None) -> str | None:
    """``plan_changes.request_text``; for the holder the request must be a message the
    athlete wrote in VibeSynergy, and one message carries one change."""
    if not requested_by_athlete or holds(rt) is None:
        return plan_changes.request_text(rt.engine, requested_by_athlete, request_ref)
    from vibesynergy.query import plan_concepts

    found = _message(rt, request_ref)
    author = identity.current_connection().author
    if not plan_concepts.use_request(rt.engine, found["ref"], author=author, concept_id=0):
        raise plan_changes.ChangeError(f"{found['ref']} was just used for another change.")
    return found["text"][: plan_changes.REQUEST_LIMIT]


def agreement(rt: Any, confirmation: Any) -> tuple[str, str]:
    """``(his words, reference)`` of the athlete's yes behind the holder's
    ``athlete_confirmed``: ``confirmation`` names the message itself."""
    found = _message(rt, confirmation)
    if not plan_proposals.is_yes(found["text"]):
        raise plan_changes.ChangeError(
            f"Refused: {found['ref']} does not read as an explicit yes. Nothing was changed."
        )
    return found["text"][: chat_approval.CONFIRMATION_LIMIT], found["ref"]


# --- more room: what applies at once -----------------------------------------------------------


def prepare(rt: Any, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The call as it will be checked, stored and undone: without empty values, and a new
    session that lands on a stored one (same day and slot) named as that session, so it is
    judged, and undone, as the change it really is."""
    out = {k: v for k, v in arguments.items() if v is not None}
    if tool != "vibesynergy_plan_session_set" or out.get("session_id"):
        return out
    from vibesynergy.query import plan_model

    plan_id = plan_model.current_plan_id(rt.engine)
    if plan_id is None:
        return out
    ident, _ = _new_row(rt, plan_id, out)
    with rt.engine.connect() as conn:
        if chat_approval._session(conn, ident):  # pyright: ignore[reportPrivateUsage]
            out["session_id"] = ident
    return out


def _new_row(rt: Any, plan_id: str, a: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    from vibesynergy.query import plan_model

    return plan_model.session_row(
        rt.engine,
        plan_id=plan_id,
        session_id=a.get("session_id"),
        day=date.fromisoformat(str(a.get("date"))),
        name=a.get("name") or "",
        sport=a.get("sport") or plan_model.stored_sport(rt.engine, a.get("session_id")),
        description=a.get("description") or "",
        slot=a.get("slot"),
        template=a.get("template"),
    )


def _family(row: dict[str, Any]) -> str:
    from vibesynergy.query import plan

    return plan.item_family(row) or _text(row.get("sport")) or "other"


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _own_changes(conn: Any, plan_id: str) -> set[int]:
    """The plan versions the AI coach made by itself in full AI mode."""
    rows = conn.execute(
        select(plan_chat_change.c.version, plan_chat_change.c.undo).where(
            plan_chat_change.c.kind == KIND, plan_chat_change.c.version.is_not(None)
        )
    ).all()
    return {r.version for r in rows if (r.undo or {}).get("plan_id") == plan_id}


def athletes_versions(engine: Any, plan_id: str) -> tuple[set[int], set[int]]:
    """``(the athlete's, the AI coach's own)`` plan versions. The athlete's: what he set or
    edited in the portal, approved, agreed to in a chat, or had an app change. A single change
    by an app counts as his unless it is recorded as made in full AI mode: the app's role of
    today does not tell on whose word it wrote then. A whole revision is no single edit."""
    from vibesynergy.query import plan_builder

    out = plan_builder.agreements(engine, plan_id, release=True)
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_version.c.n, plan_version.c.author, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id, plan_version.c.n > 1
            )
        ).all()
        mine = _own_changes(conn, plan_id)
    out |= {
        r.n
        for r in rows
        if str(r.author).startswith("client:") and "revision" not in (r.summary or {})
    }
    return out - mine, mine


def _athletes_session(rt: Any, row: dict[str, Any], own: set[int], mine: set[int]) -> bool:
    """He set, edited or approved it, or it was written by hand."""
    from vibesynergy.query import plan_builder, workout_method

    if row["version"] in own or row["version"] in mine:
        return row["version"] in own
    return plan_builder._hand_made(  # pyright: ignore[reportPrivateUsage]
        rt.engine, row, workout_method.versions(rt.engine)
    )


def _subjects(
    tool: str, a: dict[str, Any], before: dict[str, Any] | None, after: dict[str, Any] | None
) -> list[str]:
    """What a change is about, to recognise it once the athlete undid it."""
    if tool in (WEEK, TARGET):
        return [f"week:{int(a.get('week') or 0)}"]
    out = [f"session:{a['session_id']}"] if a.get("session_id") else []
    if after is not None:
        out.append(f"day:{after['date'].isoformat()}:{_family(after)}")
    elif before is not None:
        out.append(f"day:{before['date'].isoformat()}:{_family(before)}")
    return out


def _undone(conn: Any, plan_id: str, subjects: list[str]) -> bool:
    rows = conn.execute(
        select(plan_chat_change.c.summary, plan_chat_change.c.undo).where(
            plan_chat_change.c.kind == KIND,
            plan_chat_change.c.status.in_((chat_approval.UNDOING, chat_approval.UNDONE)),
        )
    ).all()
    return any(
        (r.undo or {}).get("plan_id") == plan_id
        and set((r.summary or {}).get("subjects") or []) & set(subjects)
        for r in rows
    )


def _rejected(conn: Any, tool: str, arguments: dict[str, Any]) -> bool:
    rows = conn.execute(
        select(plan_proposal.c.arguments).where(
            plan_proposal.c.tool == tool, plan_proposal.c.status == plan_proposals.REJECTED
        )
    ).scalars()
    ident = {"session_id": arguments["session_id"]} if arguments.get("session_id") else {}
    return any({**ident, **(r or {})} == arguments for r in rows)


def _blocked_day(rt: Any, day: date) -> bool:
    """A day he does not train: a rest day of his plan settings, or an event that leaves no
    room for training."""
    from vibesynergy.query import plan_builder, races

    if day.weekday() in plan_builder.rest_days(plan_builder.chosen_settings(rt.settings.data_dir)):
        return True
    return any(
        (event.get("effect") or {}).get("blocks_day")
        for event in races.event_rows(rt.engine, day, day)
    )


def _race_day(rt: Any, day: date) -> bool:
    from vibesynergy.query import races

    return bool(races.rows(rt.engine, day, day, day))


def _paused(rt: Any, day: date, family: str) -> bool:
    from vibesynergy.query import limits

    return family in limits.paused_sports(limits.active_rows(rt.engine), day)


def _week(conn: Any, plan_id: str, monday: date) -> dict[str, Any]:
    row = (
        conn.execute(
            select(plan_week).where(plan_week.c.plan_id == plan_id, plan_week.c.monday == monday)
        )
        .mappings()
        .first()
    )
    return dict(row) if row else {}


def _targets(conn: Any, plan_id: str, week: int | None) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        select(plan_target).where(plan_target.c.plan_id == plan_id, plan_target.c.week == week)
    ).mappings()
    return {str(r["sport"]): dict(r) for r in rows}


def _over_target(
    conn: Any, plan_id: str, before: dict[str, Any] | None, after: dict[str, Any]
) -> str | None:
    """Whether the change gives this sport more in its week than the week's target. Time and
    distance are each held to their own target; a week without either has nothing to hold it
    to, so more waits for the athlete."""
    family, monday = _family(after), _monday(after["date"])
    rows = [
        dict(r)
        for r in conn.execute(
            select(plan_session).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == "planned",
                plan_session.c.date >= monday,
                plan_session.c.date <= monday + timedelta(days=6),
            )
        ).mappings()
    ]
    same = [r for r in rows if _family(r) == family]
    rest = [r for r in same if before is None or r["id"] != before["id"]]
    week = _week(conn, plan_id, monday)
    target = _targets(conn, plan_id, week.get("n")).get(family, {})
    hours = (week.get("hours") or {}).get(family)
    ceiling = {
        "duration_s": target.get("time_s") or (float(hours) * 3600 if hours else None),
        "distance_m": target.get("distance_m"),
    }
    found = None
    for key, slack in (("duration_s", SLACK_S), ("distance_m", 0)):
        now = sum(float(r[key] or 0) for r in same)
        then = sum(float(r[key] or 0) for r in rest) + float(after.get(key) or 0)
        if then <= now:
            continue
        if ceiling[key] is None:
            if key == "duration_s" and ceiling["distance_m"] is None:
                found = "no_target"
        elif then > ceiling[key] + slack:
            return "over_target"
    return found


def _raises(old: Any, new: Any) -> bool:
    return new is not None and (old is None or float(new) > float(old))


def _week_blockers(rt: Any, conn: Any, plan_id: str, tool: str, a: dict[str, Any]) -> list[str]:
    """A higher target or more hours for a week: only for a sport the week already has, and
    only while the week stays within the hours the athlete has."""
    from vibesynergy.query import plan_builder, plan_week_hours

    number = int(a.get("week") or 0)
    row = (
        conn.execute(
            select(plan_week).where(plan_week.c.plan_id == plan_id, plan_week.c.n == number)
        )
        .mappings()
        .first()
    )
    stored = _targets(conn, plan_id, number)
    old_hours = {str(k): float(v) for k, v in ((row or {}).get("hours") or {}).items() if v}
    if tool == TARGET:
        given = {_text(a.get("sport")): {k: a.get(k) for k in chat_approval.TARGET_KEYS}}
    else:
        given = {_text(k): dict(v or {}) for k, v in (a.get("targets") or {}).items()}
    new_hours = {_text(k): float(v or 0) for k, v in (a.get("hours") or {}).items()}
    more: set[str] = set()
    out: list[str] = []
    for sport, values in given.items():
        old = stored.get(sport) or {}
        up = {k for k in chat_approval.TARGET_KEYS if _raises(old.get(k), values.get(k))}
        if not up:
            continue
        more.add(sport)
        if "time_s" not in up and values.get("time_s") is None:
            out.append("hours_unknown")  # more distance or load, and no time to hold it to
    more |= {k for k, v in new_hours.items() if v > old_hours.get(k, 0)}
    if not more:
        return out
    if more - set(stored) - set(old_hours):
        out.append("no_target")
    chosen = plan_builder.chosen_settings(rt.settings.data_dir)
    most = chosen.get("hours_max")
    covers = plan_week_hours.covers_of(chosen)

    def counts(sport: str) -> bool:
        return plan_week_hours.counts({"sport": sport}, (), covers)

    if not isinstance(most, (int, float)) or isinstance(most, bool):
        return [*out, "hours_unknown"]
    if any(not counts(sport) for sport in more):
        out.append("hours_unknown")  # his hours say nothing about this sport
    after = {k: float(v.get("time_s") or 0) / 3600 for k, v in stored.items()}
    after |= {k: float(v.get("time_s") or 0) / 3600 for k, v in given.items()}
    hours = {**old_hours, **new_hours} if "hours" not in a else new_hours
    # Per sport the larger of the two ways a week says it, so neither hides the other.
    total = sum(max(after.get(k, 0), hours.get(k, 0)) for k in set(after) | set(hours) if counts(k))
    if total > float(most) + SLACK_S / 3600:
        out.append("hours")
    return out


def blockers(
    rt: Any,
    level: str,
    tool: str,
    arguments: dict[str, Any],
    *,
    today: date,
    horizon: tuple[date, date],
    revision_running: bool,
) -> list[str]:
    """Why the holder's change does not apply at once: ``HELD`` and ``chat_approval.HELD``
    codes, empty when it may. ``arguments`` as ``prepare`` gives them."""
    from vibesynergy.query import plan_model

    if tool not in (*SESSION_TOOLS, WEEK, TARGET):
        return ["tool"]
    if level not in (DAYS, PLAN):
        return ["level"]
    a = arguments
    # The checks every change that applies by itself has: the days, a finished session, a
    # running revision and the safety floor.
    base = chat_approval.blockers(
        rt,
        tool,
        a,
        confirmation="yes",
        today=today,
        horizon=horizon,
        revision_running=revision_running,
    )
    out = [c for c in base if c not in ("season", "target_up")]
    plan_id = plan_model.current_plan_id(rt.engine)
    if plan_id is None:
        return out
    own, mine = athletes_versions(rt.engine, plan_id)
    before = after = None
    with rt.engine.connect() as conn:
        if tool in (WEEK, TARGET):
            only_note = tool == WEEK and not set(a) - {"week", "note"}
            if level != PLAN and not only_note:
                out.append("level")
            number = int(a.get("week") or 0)
            version = conn.execute(
                select(plan_week.c.version).where(
                    plan_week.c.plan_id == plan_id, plan_week.c.n == number
                )
            ).scalar()
            touched = {version}
            if not only_note:
                touched |= {t["version"] for t in _targets(conn, plan_id, number).values()}
                out += _week_blockers(rt, conn, plan_id, tool, a)
            if touched & own:
                out.append("athlete")
        else:
            if a.get("session_id"):
                before = chat_approval._session(  # pyright: ignore[reportPrivateUsage]
                    conn, str(a["session_id"])
                )
            if tool == "vibesynergy_plan_session_set":
                after = _new_row(rt, plan_id, a)[1]
            elif before is not None and tool == "vibesynergy_plan_session_move":
                after = {**before, "date": date.fromisoformat(str(a.get("date")))}
            elif before is not None and a.get("put_back"):
                after = before
            if before is not None and _athletes_session(rt, before, own, mine):
                out.append("athlete")
            days = {row["date"] for row in (before, after) if row is not None}
            if any(_race_day(rt, day) for day in days):
                out.append("race")
            if after is not None:
                day, family = after["date"], _family(after)
                if _blocked_day(rt, day):
                    out.append("rest_day")
                if _paused(rt, day, family):
                    out.append("limit")
                fill = before is None and plan_proposals.is_horizon_fill(
                    rt.engine, tool, a, horizon
                )
                planned = before if before and before["status"] == "planned" else None
                if not fill and (over := _over_target(conn, plan_id, planned, after)):
                    out.append(over)
        if _undone(conn, plan_id, _subjects(tool, a, before, after)):
            out.append("undone")
        if _rejected(conn, tool, a):
            out.append("rejected")
    return list(dict.fromkeys(out))


def held_text(codes: list[str]) -> str:
    known = {**chat_approval.HELD, **HELD}
    return "; ".join(known[c] for c in codes if c in known)


def _base_version(engine: Any, plan_id: str | None, a: dict[str, Any]) -> int | None:
    """The version of what the call changes, so the same call is a new change only once
    something else happened to it."""
    if plan_id is None:
        return None
    with engine.connect() as conn:
        if a.get("session_id"):
            query = select(plan_session.c.version).where(plan_session.c.id == a["session_id"])
        elif a.get("week"):
            query = select(plan_week.c.version).where(
                plan_week.c.plan_id == plan_id, plan_week.c.n == int(a["week"])
            )
        else:
            return None
        return conn.execute(query).scalar()


def _standing(engine: Any, author: str, tool: str, a: dict[str, Any]) -> dict[str, Any] | None:
    """The same call's change that still stands as it was made (a retry), or None."""
    with engine.connect() as conn:
        ids = conn.execute(
            select(plan_chat_change.c.id, plan_chat_change.c.arguments)
            .where(
                plan_chat_change.c.kind == KIND,
                plan_chat_change.c.author == author,
                plan_chat_change.c.tool == tool,
                plan_chat_change.c.status == chat_approval.APPLIED,
            )
            .order_by(plan_chat_change.c.id.desc())
        ).all()
    for ident, arguments in ids:
        # A new session is stored without its id; sent again it is recognised as that session.
        if {"session_id": a.get("session_id"), **arguments} == {"session_id": None, **a}:
            found = chat_approval.get(engine, ident)
            return found if found and found["undo_available"] else None
    return None


def apply(
    rt: Any, tool: str, arguments: dict[str, Any], *, reason: str, author: str, app: str
) -> dict[str, Any]:
    """Carry out one change that ``blockers`` let through, once, with its Undo."""
    from vibesynergy.query import plan_model

    standing = _standing(rt.engine, author, tool, arguments)
    if standing is not None:
        return {**standing, "replay": True}
    plan_id = plan_model.current_plan_id(rt.engine)
    before = None
    after = None
    with rt.engine.connect() as conn:
        if arguments.get("session_id"):
            before = chat_approval._session(  # pyright: ignore[reportPrivateUsage]
                conn, str(arguments["session_id"])
            )
    if tool == "vibesynergy_plan_session_set" and plan_id is not None:
        ident, after = _new_row(rt, plan_id, arguments)
        subject = {**arguments, "session_id": ident}
    else:
        subject = arguments
        if before is not None and arguments.get("date"):
            after = {**before, "date": date.fromisoformat(str(arguments["date"]))}
    digest = hashlib.sha256(
        json.dumps(
            [tool, arguments, plan_id, _base_version(rt.engine, plan_id, arguments)],
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()[:24]
    return chat_approval.apply(
        rt,
        tool=tool,
        arguments=arguments,
        reason=reason,
        confirmation="",
        key=f"full-ai-{digest}",
        author=author,
        app=app,
        kind=KIND,
        subjects=_subjects(tool, subject, before, after),
    )
