"""Full AI mode (#844), step 4: what the AI coach may change in the plan by itself.

Only the **holder** of an active full AI mode is concerned (``holds``); every other
connection keeps the rules it had. The setting is read again on every call, so switching the
mode off, or taking the role away, also stops a run that is under way.

Two sides, both decided here by code and never by what the AI coach says about them:

- **More room** (``blockers``): a change to a session or week inside the plan horizon applies
  at once when it fits the level (``days`` or ``plan``) and none of the ``HELD`` reasons
  applies. It is stored like a change agreed in a chat (``chat_approval.apply``, ``kind``
  ``full_ai``), so it has the same log, notice and Undo. Anything else stays a proposal.
- **Less room** (``refusal``, ``request``, ``chat_yes``): an AI coach that wakes up by itself
  has no athlete in the session, so what always stays with the athlete is a proposal. He
  approves it with a tap, or with a short yes in the chat that the server can tie to exactly
  that proposal. What the AI coach says about his wishes counts for nothing.

**What counts as the athlete's own**: a session or week he set, edited or approved by itself.
A whole season or revision he applied in one go is the starting point the AI coach works
from, not an agreement about each session in it (the same line as ``agreements(release=True)``).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import or_, select

from vibesynergy.mcp import identity, roles
from vibesynergy.query import chat_approval, plan_changes, plan_proposals
from vibesynergy.store.schema import (
    audit_log,
    chat_message,
    checkin,
    injury,
    injury_log,
    plan_chat_change,
    plan_proposal,
    plan_revision,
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
YES_WORDS = 4  # "Ja, doe maar" is a yes; a sentence with "ok" in it may be about anything
# What the safety floor is read from and an AI coach can write.
FLOOR_INPUTS = (
    "vibesynergy_checkin",
    "vibesynergy_edit_note",
    "vibesynergy_log_injury",
    "vibesynergy_sleep_check_set",
)
# On an open complaint each of these can make the floor milder.
COMPLAINT_SHAPE = (
    "timing",
    "date",
    "pain_rest",
    "pain_movement",
    "pain_exercise",
    "pain_exercise_sport",
    "pain_after",
    "pain_night",
    "frequency",
    "duration",
    "course",
)
# Except when it says that it is worse.
WORSE = {"course": "worse", "pain_night": True, "frequency": "continuous", "duration": "persistent"}
SCORE_FIRST = (
    "a milder complaint needs the athlete's own score: ask him for the number (0 to 10) and log "
    "it while that message of his waits for your answer"
)
LIGHT = ("core", "mobility")
LIGHT_FILL_S = 3600  # a core or mobility session that fits a free slot without a week target
SLACK_S = 300  # a week's sessions are rounded to 5 minutes, so its target is met within that

# Why a change waits for the athlete: written for the model.
HELD = {
    "level": "the athlete chose that you ask first for this kind of change",
    "athlete": "the athlete set, edited or approved this himself",
    "mode": "the athlete switched full AI mode off or gave it to another AI coach just now",
    "moved": "the plan changed while you were writing: read it again first",
    "undone": "the athlete undid a change like this before: only make it when he asks",
    "rejected": "the athlete turned this proposal down before",
    "race": "the athlete has a race that day",
    "rest_day": "the athlete does not train on that day",
    "limit": "a limit of the athlete pauses this sport on that day",
    "over_target": "it would take the week above its target for this sport",
    "no_target": "the week has no target for this sport to stay within",
    "complaint": "the athlete logged a complaint: the plan stays as it is until he agrees",
    "diary": "you wrote in his diary yourself today, so only an easier session applies at once",
    "hours": "it would take the week above the hours the athlete has",
    "hours_unknown": "it cannot be checked against the hours the athlete has",
}
# Tools whose effect others see, that delete, or that start paid runs (section 3).
REFUSED = {
    "vibesynergy_activity_publish": "publishing is the athlete's own choice",
    "vibesynergy_activity_unpublish": "taking something offline is the athlete's own choice",
    "vibesynergy_media_delete": "deleting is the athlete's own choice",
    "vibesynergy_media_restore": "showing a hidden photo again is the athlete's own choice",
    "vibesynergy_kb_upsert": "suggest it with vibesynergy_kb_propose_change instead",
    "vibesynergy_edit_note": "his notes are his own; add one with vibesynergy_add_note",
    "vibesynergy_harness_run": "a paid run is started by the athlete or the schedule",
}
# His own words in the chat are enough here, so these open while his newest message there
# waits for its answer, and close again with that answer.
WHILE_ASKED = {
    "vibesynergy_activity_set_texts": "his public texts are his own",
    "vibesynergy_activity_restore_text": "his public texts are his own",
    "vibesynergy_checkin": "the check-in holds his own answers",
    "vibesynergy_sleep_check_set": "he decides whether a night counts",
    "vibesynergy_manual_add": "what he measured or did is his own to say",
    "vibesynergy_strength_baseline_set": "the weights he lifts are his own numbers",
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
    if tool == "vibesynergy_media_update" and _text(arguments.get("visibility")) not in (
        "",
        "private",
    ):
        why = "showing a photo or video to others is the athlete's own choice"
    if tool in ("vibesynergy_issue_create", "vibesynergy_issue_comment") and arguments.get("file"):
        why = "what others can read is filed by the athlete; make a draft (file=false)"
    if _text(arguments.get("approval_id")):
        # A reference is not tied to one change, and here nobody sits next to the AI coach.
        why = (
            "leave approval_id out; the change is then stored as a proposal, and it is carried "
            "out when the athlete approves it"
        )
    diary = tool in ("vibesynergy_log_injury", "vibesynergy_checkin", "vibesynergy_sleep_check_set")
    if (why is None and asked is None and not diary) or holds(rt) is None:
        return None
    waits = _asking(rt)
    if why is None and tool == "vibesynergy_log_injury":
        why = _milder_complaint(rt, arguments, waits)
    elif why is None and diary:
        why = _over_his_answer(rt, tool, arguments)
    if why is None and (asked is None or waits is not None):
        return None
    why = why or f"{asked}, and no message of his in the chat waits for an answer"
    return (
        f"Refused in full AI mode: {why}. Nothing was changed. What only the athlete does, he "
        "does in VibeSynergy: tell him where."
    )


def _milder_complaint(rt: Any, a: dict[str, Any], waits: str | None) -> str | None:
    """The safety floor is read from the complaints, so on an open one the holder may log the
    same or worse. A better score needs that very number in the athlete's waiting message;
    that a complaint is over he says himself, in the portal."""
    if _text(a.get("status")) == "resolved":
        return "only the athlete says that a complaint is over"
    ill = _text(a.get("kind")) == "illness"
    # Whatever the side ("the knee" may be the sore one), spelled as the diary spells it.
    part = re.sub(r"[ -]", "_", _text(a.get("body_part")))
    same = [
        injury.c.id == str(a["injury_id"])
        if a.get("injury_id")
        else or_(injury.c.body_part == part, injury.c.kind == ("illness" if ill else ""))
    ]
    with rt.engine.connect() as conn:
        rows = conn.execute(select(injury).where(*same, injury.c.status != "resolved")).all()
        last = [
            conn.execute(
                select(injury_log)
                .where(injury_log.c.injury_id == r.id)
                .order_by(injury_log.c.date.desc())
                .limit(1)
            ).first()
            for r in rows
        ]
    if not rows:
        return None
    pain = a.get("pain")
    if isinstance(pain, int) and _his_score(waits or "", pain):
        return None
    kinds = {r.kind for r in rows}
    status = _text(a.get("status"))
    shaped = {k for k in COMPLAINT_SHAPE if a.get(k) is not None}
    if (
        any(k not in WORSE or (a[k] is not WORSE[k] and _text(a[k]) != WORSE[k]) for k in shaped)
        or (a.get("kind") and {_text(a["kind"])} != kinds)
        or (status and status != "active")
        or (a.get("affects_movement") is not None and pain is None)
    ):
        return SCORE_FIRST
    if pain is None and not shaped and not ill:
        return None  # no entry for the day is written
    for entry in last:
        if entry is not None and (
            (pain is not None and pain < entry.pain)
            or (pain is None and entry.pain > 0 and "illness" not in kinds)
            or (entry.affects_movement and not a.get("affects_movement"))
            or (entry.course == "worse" and _text(a.get("course")) != "worse")
        ):
            return SCORE_FIRST
    return None


# What stands around a score in a sentence about the pain: "is nu een 2", not "2 days".
_SCORE_BEFORE = (
    r"(?:is|een|a|an|nu|now|nog|still|only|maar|score|cijfer|level|of|to|naar"
    r"|ongeveer|about|rond|around)"
)
_SCORE_AFTER = (
    r"(?=\W*(?:$|(?:nu|now|vandaag|today|en|and|maar|but|bij|when|with|met|in)\b)|\s*[,)])"
)


def _his_score(message: str, pain: int) -> bool:
    """Whether his message gives this pain score: "4/10", "4 out of 10", the bare number as
    an answer, or "the pain is a 4". Not any number he writes, such as how long it hurts."""
    number = rf"(?<![\d.,:]){pain}(?![\d]|[.,:]\d)"
    if re.fullmatch(rf"\W*(?:(?:een|nu|a|now)\s+)*{number}\W*", message, re.IGNORECASE):
        return True
    return any(
        re.search(rf"{number}\s*(?:/|op de|op|out of)\s*10\b", part, re.IGNORECASE)
        or re.search(
            rf"(?:pijn|\bpain|\bsore)(?:\w*|.*?\b{_SCORE_BEFORE})\s*[:=]?\s*{number}{_SCORE_AFTER}",
            part,
            re.IGNORECASE,
        )
        for part in re.split(r"[.!?;\n]+(?!\d)", message)
    )


def _over_his_answer(rt: Any, tool: str, a: dict[str, Any]) -> str | None:
    """What he answered himself for a day stays."""
    from vibesynergy.core.timeutil import today_in

    try:
        day = date.fromisoformat(str(a["date"])) if a.get("date") else None
    except ValueError:
        return None  # the tool says what is wrong with the date
    day = day or today_in(rt.settings.timezone)
    with rt.engine.connect() as conn:
        found = conn.execute(select(checkin).where(checkin.c.date == day)).mappings().first()
    if found is None:
        return None
    if tool == "vibesynergy_sleep_check_set":
        changed = found["sleep_incomplete"] is not None
    else:
        changed = any(
            v is not None and found.get(k) is not None and found[k] != v
            for k, v in a.items()
            if k != "date"
        )
    return "he answered this for that day already" if changed else None


def _asking(rt: Any) -> str | None:
    """The recent message of the athlete in the main chat that waits for its answer right
    now, or None."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import chat

    found = chat.unanswered(rt.engine)
    oldest = utc_now() - timedelta(hours=plan_proposals.APPROVAL_HOURS)
    return str(found["text"]) if found is not None and found["created_at"] >= oldest else None


def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def request(rt: Any, requested_by_athlete: bool, request_ref: str | None) -> str | None:
    """``plan_changes.request_text``. The holder's own word that the athlete asked for a race,
    a setting or a released replan is no approval, so for it there is no request: the change
    is stored as a proposal he approves."""
    found = plan_changes.request_text(rt.engine, requested_by_athlete, request_ref)
    return None if holds(rt) is not None else found


def chat_yes(rt: Any, tool: str, arguments: dict[str, Any], confirmation: Any) -> int | None:
    """The open proposal the athlete said yes to in the main chat, or None. The holder names
    his message (``chat:<id>``); the server checks that it is a short yes, recent and not used
    before, that it directly answers a message of the AI coach that shows this proposal, and
    that exactly this change was the only one of this AI coach waiting."""
    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.query import chat, plan_concepts

    ref = "".join(str(confirmation or "").split())
    if not ref.startswith("chat:") or plan_concepts.request_usable(rt.engine, ref):
        return None
    main = chat.main_session(rt.engine)
    with rt.engine.connect() as conn:
        said = conn.execute(
            select(chat_message).where(chat_message.c.id == int(ref.partition(":")[2]))
        ).first()
        if said is None or main is None or said.session_id != main["id"]:
            return None
        asked = conn.execute(
            select(chat_message)
            .where(chat_message.c.session_id == said.session_id, chat_message.c.seq < said.seq)
            .order_by(chat_message.c.seq.desc())
            .limit(1)
        ).first()
        waiting = conn.execute(
            select(plan_proposal).where(
                plan_proposal.c.status == plan_proposals.OPEN,
                plan_proposal.c.author == identity.current_connection().author,
            )
        ).all()
    if (said.page or {}).get("spoken"):
        return None  # a yes heard in a live conversation can be misheard (#1048)
    if len(str(said.text).split()) > YES_WORDS or not plan_proposals.is_plain_yes(said.text):
        return None
    if asked is None or asked.role != chat.ASSISTANT or len(waiting) != 1:
        return None
    [only] = waiting
    given = plan_proposals.resolved(rt.engine, tool, arguments)
    if only.tool != tool or only.arguments != given:
        return None
    if {item["proposal"] for item in asked.tools or [] if item.get("proposal")} != {only.id}:
        return None  # the question he answered was about something else
    oldest = utc_now() - timedelta(hours=plan_proposals.APPROVAL_HOURS)
    if not oldest <= only.created_at <= asked.created_at:
        return None
    if asked.updated_at > said.created_at:
        return None  # an answer put in the place of a failed one: it came after his words
    author = identity.current_connection().author
    used = plan_concepts.use_request(rt.engine, ref, author=author, concept_id=0)
    return only.id if used else None


# --- more room: what applies at once -----------------------------------------------------------


def prepare(rt: Any, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The call as it will be checked, stored and undone (``plan_proposals.resolved``)."""
    return plan_proposals.resolved(rt.engine, tool, arguments, skipped=True)


def _new_row(rt: Any, plan_id: str, a: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    from vibesynergy.query import plan_model

    sport, slot = plan_model.kept(rt.engine, a.get("session_id"), a.get("sport"), a.get("slot"))
    day = date.fromisoformat(str(a.get("date")))
    return plan_model.session_row(
        rt.engine,
        plan_id=plan_id,
        session_id=a.get("session_id") or plan_model.place(rt.engine, plan_id, day, slot, sport)[0],
        day=day,
        name=a.get("name") or "",
        sport=sport,
        description=a.get("description") or "",
        slot=slot,
        template=a.get("template"),
    )


def family_of(row: dict[str, Any]) -> str:
    from vibesynergy.query import plan

    return plan.item_family(row) or _text(row.get("sport")) or "other"


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def own_versions(conn: Any, plan_id: str) -> set[int]:
    """The plan versions the AI coach made by itself in full AI mode."""
    rows = conn.execute(
        select(plan_chat_change.c.version, plan_chat_change.c.undo).where(
            plan_chat_change.c.kind == KIND, plan_chat_change.c.version.is_not(None)
        )
    ).all()
    whole = conn.execute(
        select(plan_revision.c.version, plan_revision.c.cause).where(
            plan_revision.c.plan_id == plan_id
        )
    ).all()
    return {r.version for r in rows if (r.undo or {}).get("plan_id") == plan_id} | {
        r.version for r in whole if (r.cause or {}).get(KIND)
    }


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
        mine = own_versions(conn, plan_id)
    out |= {
        r.n
        for r in rows
        if str(r.author).startswith("client:") and "revision" not in (r.summary or {})
    }
    return out - mine, mine


def put_back(engine: Any, plan_id: str) -> tuple[set[str], set[int]]:
    """``(session ids, week numbers)`` he edited himself and that the undo of a revision put
    back as he had them: the newest version is that undo's, the contents are still his."""
    from vibesynergy.query import plan_builder

    sessions, weeks, undone = plan_builder.own_edits(engine, plan_id)
    if not undone:
        return set(), set()
    s, w = plan_session.c, plan_week.c
    with engine.connect() as conn:
        ids = conn.scalars(select(s.id).where(s.plan_id == plan_id, s.version.in_(undone)))
        numbers = conn.scalars(select(w.n).where(w.plan_id == plan_id, w.version.in_(undone)))
        return set(ids) & sessions, set(numbers) & weeks


def athletes_session(rt: Any, row: dict[str, Any], own: set[int], mine: set[int]) -> bool:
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
        out.append(f"day:{after['date'].isoformat()}:{family_of(after)}")
    elif before is not None:
        out.append(f"day:{before['date'].isoformat()}:{family_of(before)}")
    return out


def revision_subjects(changes: dict[str, list]) -> list[str]:
    """The same for a whole revision: its weeks, its sessions and their days and sports."""
    out = {f"week:{i['week']}" for kind in ("weeks", "targets") for i in changes[kind]}
    for item in changes["sessions"]:
        out.add(f"session:{item['id']}")
        for state in (item["before"], item["after"]):
            if state is not None:
                out.add(f"day:{state['date']}:{family_of(state)}")
    return sorted(out)


def undone(conn: Any, plan_id: str, subjects: list[str]) -> bool:
    rows = conn.execute(
        select(plan_chat_change.c.summary, plan_chat_change.c.undo).where(
            plan_chat_change.c.kind == KIND,
            plan_chat_change.c.status.in_((chat_approval.UNDOING, chat_approval.UNDONE)),
        )
    ).all()
    whole = conn.execute(
        select(plan_revision.c.cause, plan_revision.c.changes).where(
            plan_revision.c.plan_id == plan_id, plan_revision.c.status == "reverted"
        )
    ).all()
    for r in whole:
        if (r.cause or {}).get(KIND) and set(revision_subjects(r.changes)) & set(subjects):
            return True
    return any(
        (r.undo or {}).get("plan_id") == plan_id
        and set((r.summary or {}).get("subjects") or []) & set(subjects)
        for r in rows
    )


def rejected(conn: Any, tool: str, subjects: list[str]) -> bool:
    """He turned down a proposal about the same session, day and sport, or week. Whatever the
    call looks like now, he said no to a change there."""
    from vibesynergy.query import plan

    rows = conn.execute(
        select(plan_proposal.c.tool, plan_proposal.c.arguments).where(
            plan_proposal.c.tool.in_((*SESSION_TOOLS, *WEEK_TOOLS)),
            plan_proposal.c.status == plan_proposals.REJECTED,
        )
    ).all()
    for r in rows:
        a = r.arguments or {}
        if r.tool in WEEK_TOOLS:
            about = {f"week:{a.get('week')}"} if tool in WEEK_TOOLS else set()
        elif a.get("session_id"):
            about = {f"session:{a['session_id']}"}
        else:
            about = {f"day:{a.get('date')}:{plan.item_family(a) or _text(a.get('sport'))}"}
        if about & set(subjects):
            return True
    return False


# Not the athlete's thresholds: only to hold two sessions of one sport against each other.
YARDSTICK: dict[str, Any] = {
    "ftp": 200.0,
    "css": 120.0,
    "threshold_pace": 300.0,
    "lthr": {"run": 165.0},
    "max_hr": {"run": 185.0},
    "rest_hr": 55.0,
}


def _intensity(row: dict[str, Any]) -> float | None:
    """How hard its steps are: their load per hour, against the same made-up thresholds for
    every session, so two of them can be compared. None without steps that say it."""
    from vibesynergy.query import own_load, planned_load

    seconds = float(row.get("duration_s") or 0)
    steps = (row.get("workout") or {}).get("steps") or []
    found = planned_load.planned_load(steps, family_of(row), own_load.Inputs(**YARDSTICK))
    return found[0] / seconds * 3600 if found and seconds else None


def easier(before: dict[str, Any] | None, after: dict[str, Any]) -> bool:
    """The planned session made no longer, no harder and not hard: always the careful side."""
    from vibesynergy.query import plan_model, safety_floor

    if before is None or before["status"] != "planned" or not after.get("duration_s"):
        return False
    words = f"{after.get('name') or ''} {plan_model.session_text(after)}"
    was, now = _intensity(before), _intensity(after)
    # A shorter session keeps its warm-up, so a little more or less per hour says nothing.
    harder = now is not None and was is not None and now > was * 1.1
    return (
        float(after["duration_s"]) <= float(before["duration_s"] or 0)
        and not harder
        and safety_floor.title_band(words) != "hard"
    )


def wrote_diary(conn: Any) -> bool:
    """This AI coach wrote something in the last day that the safety floor is read from."""
    from vibesynergy.core.timeutil import utc_now

    return (
        conn.execute(
            select(audit_log.c.id)
            .where(
                audit_log.c.client_id == identity.current_connection().client,
                audit_log.c.action.in_(FLOOR_INPUTS),
                audit_log.c.outcome == "ok",
                audit_log.c.at >= utc_now() - timedelta(hours=24),
            )
            .limit(1)
        ).first()
        is not None
    )


def blocked_day(rt: Any, day: date) -> bool:
    """A day he does not train: a rest day of his plan settings, or an event that leaves no
    room for training."""
    from vibesynergy.query import plan_builder, races

    if day.weekday() in plan_builder.rest_days(plan_builder.chosen_settings(rt.settings.data_dir)):
        return True
    return any(
        (event.get("effect") or {}).get("blocks_day")
        for event in races.event_rows(rt.engine, day, day)
    )


def race_day(rt: Any, day: date) -> bool:
    """Any day of a race, also the later ones of a race over more days."""
    from vibesynergy.query import race_events

    return bool(race_events.listing(rt.engine, since=day, until=day, kind="race", today=day))


def pause_families(row: dict[str, Any]) -> set[str]:
    """Every sport whose pause holds this session: a core session is stored as strength
    training, so both count for it, by its slot or by its name."""
    from vibesynergy.query import plan

    named = re.search(r"\bcore\b", str(row.get("name") or ""), re.IGNORECASE)
    core = plan.plan_core_family(row.get("slot")) or (named and family_of(row) == "strength")
    return {family_of(row), "core"} if core else {family_of(row)}


def paused(rt: Any, day: date, row: dict[str, Any]) -> bool:
    from vibesynergy.query import limits

    return bool(pause_families(row) & set(limits.paused_sports(limits.active_rows(rt.engine), day)))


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
    family, monday = family_of(after), monday_of(after["date"])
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
    same = [r for r in rows if family_of(r) == family]
    rest = [r for r in same if before is None or r["id"] != before["id"]]
    week = _week(conn, plan_id, monday)
    target = _targets(conn, plan_id, week.get("n")).get(family, {})
    hours = (week.get("hours") or {}).get(family)
    most = ceiling(target, hours)
    if unmeasured(before if before and family_of(before) == family else None, after, most):
        return "no_target"  # nothing says how long it is, so nothing can hold it

    def total(items: list[dict[str, Any]]) -> dict[str, float]:
        return {k: sum(float(r[k] or 0) for r in items) for k in ("duration_s", "distance_m")}

    return over_ceiling(total(same), total([*rest, after]), most)


def over_hours(rt: Any, before: list[dict[str, Any]], after: list[dict[str, Any]]) -> bool:
    """Whether a week's planned sessions together grow past the hours the athlete has. The
    targets alone do not tell: one can go down while its sessions stay."""
    from vibesynergy.query import plan_builder, plan_week_hours

    chosen = plan_builder.chosen_settings(rt.settings.data_dir)
    most = chosen.get("hours_max")
    if not isinstance(most, (int, float)) or isinstance(most, bool):
        return False  # nothing to hold the whole to: each sport has its own target
    covers = plan_week_hours.covers_of(chosen)

    def total(rows: list[dict[str, Any]]) -> float:
        return sum(
            float(r["duration_s"] or 0)
            for r in rows
            if r["status"] == "planned"
            and plan_week_hours.counts({"sport": family_of(r)}, (), covers)
        )

    then = total(after)
    return then > total(before) and then > float(most) * 3600 + SLACK_S


def _over_hours(
    rt: Any, conn: Any, plan_id: str, before: dict[str, Any] | None, after: dict[str, Any]
) -> bool:
    monday = monday_of(after["date"])
    c = plan_session.c
    query = select(plan_session).where(
        c.plan_id == plan_id, c.date.between(monday, monday + timedelta(days=6))
    )
    rows = [dict(r) for r in conn.execute(query).mappings()]
    rest = [r for r in rows if before is None or r["id"] != before["id"]]
    return over_hours(rt, rows, [*rest, {**after, "status": "planned"}])


def ceiling(target: dict[str, Any], hours: Any) -> dict[str, float | None]:
    """The most a sport may have in a week: its target, else the week's hours for it."""
    return {
        "duration_s": target.get("time_s") or (float(hours) * 3600 if hours else None),
        "distance_m": target.get("distance_m"),
    }


def unmeasured(
    before: dict[str, Any] | None, after: dict[str, Any], most: dict[str, float | None]
) -> bool:
    """Whether the session does not say what the week's ceiling is in: a session in
    kilometres says nothing about a target in hours, nor the other way round. One that was
    like that already and gets no longer is fine."""
    by_distance = most["duration_s"] is None and most["distance_m"] is not None
    key, other = ("distance_m", "duration_s") if by_distance else ("duration_s", "distance_m")
    if after.get(key):
        return False
    if before is None or before.get(key):
        return True
    return float(after.get(other) or 0) > float(before.get(other) or 0) or not after.get(other)


def outruns(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Whether a target's distance or load rises by more than its time does. The hours the
    athlete has say nothing about kilometres, so those may only grow along with the time."""
    time = float(new.get("time_s") or 0)
    grown = time / float(old["time_s"]) if old.get("time_s") else None
    for key in ("distance_m", "load"):
        if not raises(old.get(key), new.get(key)):
            continue
        if not time or grown is None or not old.get(key):
            return True
        if float(new[key]) / float(old[key]) > max(grown, 1) * 1.01:
            return True
    return False


def over_ceiling(
    now: dict[str, float], then: dict[str, float], most: dict[str, float | None]
) -> str | None:
    """Whether a week's total goes up past its ceiling, or up with nothing to hold it to."""
    found = None
    for key, slack in (("duration_s", SLACK_S), ("distance_m", 0)):
        limit = most[key]
        if then[key] <= now[key]:
            continue
        if limit is None:
            if key == "duration_s" and most["distance_m"] is None:
                found = "no_target"
        elif then[key] > limit + slack:
            return "over_target"
    return found


def raises(old: Any, new: Any) -> bool:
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
        up = {k for k in chat_approval.TARGET_KEYS if raises(old.get(k), values.get(k))}
        if not up:
            continue
        more.add(sport)
        if outruns(old, values):
            out.append("hours_unknown")  # more distance or load than its time allows for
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
    a = arguments
    if level not in (DAYS, PLAN) and not (
        level == ASK and plan_proposals.is_horizon_fill(rt.engine, tool, a, horizon)
    ):
        return ["level"]  # asking first, only a free slot is filled, past the same checks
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
    his_sessions, his_weeks = put_back(rt.engine, plan_id)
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
            if number in his_weeks:
                out.append("athlete")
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
            if before is not None and athletes_session(rt, before, own, mine):
                out.append("athlete")
            days = {row["date"] for row in (before, after) if row is not None}
            if any(_week(conn, plan_id, monday_of(day)).get("version") in own for day in days):
                out.append("athlete")  # a week he agreed to stays as it is
            if any(race_day(rt, day) for day in days):
                out.append("race")
            if after is not None:
                day, family = after["date"], family_of(after)
                if blocked_day(rt, day):
                    out.append("rest_day")
                if paused(rt, day, after):
                    out.append("limit")
                fill = before is None and plan_proposals.is_horizon_fill(
                    rt.engine, tool, a, horizon
                )
                planned = before if before and before["status"] == "planned" else None
                over = _over_target(conn, plan_id, planned, after)
                light = (
                    fill
                    and family in LIGHT
                    and 0 < float(after.get("duration_s") or 0) <= LIGHT_FILL_S
                )
                if over and not (light and over == "no_target"):
                    out.append(over)
                if _over_hours(rt, conn, plan_id, planned, after):
                    out.append("hours")
                if not easier(planned, after) and wrote_diary(conn):
                    out.append("diary")
            if (before and before["id"] in his_sessions) or any(
                _week(conn, plan_id, monday_of(day)).get("n") in his_weeks for day in days
            ):
                out.append("athlete")
        # A complaint is a line in his diary, no reason to change what is planned (a session in
        # an empty slot still may, within a limit he set).
        if (before is not None or (tool in WEEK_TOOLS and set(a) - {"week", "note"})) and (
            conn.execute(select(injury.c.id).where(injury.c.status != "resolved")).first()
        ):
            out.append("complaint")
        subjects = _subjects(tool, a, before, after)
        if undone(conn, plan_id, subjects):
            out.append("undone")
        if rejected(conn, tool, subjects):
            out.append("rejected")
    return list(dict.fromkeys(out))


def held_text(codes: list[str]) -> str:
    known = {**chat_approval.HELD, **HELD}
    return "; ".join(known[c] for c in codes if c in known)


def _base_version(engine: Any, plan_id: str | None, a: dict[str, Any]) -> list[Any]:
    """The version of what the call changes, so the same call is a new change only once
    something else happened to it."""
    if plan_id is None:
        return []
    with engine.connect() as conn:
        if a.get("session_id"):
            query = select(plan_session.c.version).where(plan_session.c.id == a["session_id"])
        elif a.get("week"):
            query = select(plan_week.c.version).where(
                plan_week.c.plan_id == plan_id, plan_week.c.n == int(a["week"])
            )
            targets = _targets(conn, plan_id, int(a["week"]))
            return [
                conn.execute(query).scalar(),
                *sorted([sport, row["version"]] for sport, row in targets.items()),
            ]
        else:
            return []
        return [conn.execute(query).scalar()]


def standing(engine: Any, author: str, tool: str, a: dict[str, Any]) -> dict[str, Any] | None:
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

    before_now = standing(rt.engine, author, tool, arguments)
    if before_now is not None:
        return {**before_now, "replay": True}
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
