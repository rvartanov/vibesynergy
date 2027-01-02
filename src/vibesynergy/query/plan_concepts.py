"""Concept plans (#382, step 2): a staged plan an AI session writes, checks and submits.

A concept covers a date range of the plan. It keeps the athlete's request and choices, and
the weeks, targets and sessions it would change, in the shape a plan revision takes
(``plan_revision.apply``). It is a workspace: it never touches the stored plan, the calendar
mirror or a device until it is submitted.

- ``open_concept``: a concept for a range, starting from the stored plan (``stored``: only
  what is written changes) or empty (``empty``: see ``_inputs``). It records its author,
  the plan version and the range's rows at that moment, and the athlete's message its
  request rests on (``request_ref``). Without a plan the submit makes the first one.
- ``write``: weeks, targets and sessions into the concept, or ``drop`` to forget the
  concept's own change to one; each write is checked as a plan write is (steps understood,
  complete on its own, not in the past), never coached. Only the concept's author or the
  athlete's own agent writes into it or discards it.
- ``preview``: the concept against the stored plan, as the revision it would be (per week
  before and after, every change, the flags its entry would carry), what changed in the
  plan since it was opened, what moved into the past and is left out, and the plan of the
  range as it would be.
- ``check``: the plan checks (``plan_checks``) on the plan as it would be once applied:
  findings that inform, never a refusal.
- ``submit``: one plan revision through ``plan_revision.apply`` (log entry, notice, undo
  and comments as every revision). Agreements and the athlete's own sessions keep the
  existing ownership rule: unless the athlete himself submits, their changes are left out
  of the revision and returned as plan tool calls for the tool to store as proposals. The
  concept is marked submitted in the revision's own transaction (one revision per concept).
  Sessions it writes carry ``workout.origin`` ``concept``, so they never count as the
  athlete's own later.
- ``discard``: the concept is discarded; it stays listed as discarded.

Nothing here decides what the plan should be: the AI session does, with the athlete.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, insert, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import plan_guard, plan_model, plan_revision, strength_fill
from vibesynergy.store.schema import (
    audit_log,
    plan,
    plan_concept,
    plan_session,
    plan_target,
    plan_week,
)
from vibesynergy.store.schema import plan_revision as revision_table

OPEN, SUBMITTED, DISCARDED = "open", "submitted", "discarded"
STATUSES = (OPEN, SUBMITTED, DISCARDED)
STORED, EMPTY = "stored", "empty"
MAX_OPEN = 20
MAX_DAYS = 400  # a season and a bit
TITLE_LIMIT = 200
REQUEST_LIMIT = 4000
CHOICES_LIMIT = 8000
# A concept opened before there is a plan makes the first one when it is submitted.
FIRST_PLAN_NAME = "Training plan"
FIRST_PLAN_ID = "training-plan"


class ConceptError(ValueError):
    """A concept call that cannot be done, with a message that says why."""


class ConceptChanged(ConceptError):
    """The concept is not the version the caller expected: it was written meanwhile."""


def version(concept: dict[str, Any]) -> str:
    """A short stamp of what a concept (as ``get`` gives it) holds now: it changes with every
    write (its items, range and title), also within one clock tick."""
    import hashlib
    import json

    body = json.dumps(
        [
            concept.get("items"),
            concept.get("start"),
            concept.get("end"),
            concept.get("title"),
            concept.get("updated_at"),
        ],
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def shown_stamp(engine: Engine, concept: dict[str, Any]) -> str:
    """The stamp of a preview: the concept's ``version`` and that of the plan it was laid over.
    Read it before the preview; ``submit`` takes it as ``expected``."""
    return f"{version(concept)}.{plan_model.version_now(engine, concept['plan_id'])}"


def _empty_items() -> dict[str, list[dict[str, Any]]]:
    return {"weeks": [], "targets": [], "sessions": []}


def _day(value: Any, field: str = "date") -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ConceptError(f"{field}: dates look like 2026-09-24, got {value!r}") from None


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


# --- the shapes the revision tools take -------------------------------------------------------


def parse_items(
    engine: Engine,
    *,
    sessions: list[dict[str, Any]] | None,
    weeks: list[dict[str, Any]] | None,
    targets: list[dict[str, Any]] | None,
    language: str = "nl",
    data_dir: Any = None,  # the athlete's unavailable equipment (#256)
    kit: dict[str, Any] | None = None,  # the same as the concept's form said it, not yet saved
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Sessions, weeks and targets as ``vibesynergy_revision_tune`` takes them, checked and
    turned into ``plan_revision.apply``'s input. A session with ``template_id`` is built
    from the workout method in the knowledge base, in ``language`` (#273, the athlete's). Raises
    ValueError with what is wrong."""
    from vibesynergy.query import (
        limits,
        public_health,
        self_contained,
        standing_agreements,
        workout_library,
        workout_method,
        workout_rerender,
    )

    method = None
    in_force = limits.active_rows(engine)
    items: list[dict[str, Any]] = []
    for raw in sessions or []:
        if not isinstance(raw, dict):
            raise ValueError("each session is an object")
        ident = raw.get("session_id") or raw.get("id")
        if raw.get("remove"):
            if not ident:
                raise ValueError("a session to take out needs its session_id")
            items.append({"id": str(ident), "remove": True})
            continue
        if not raw.get("date"):
            raise ValueError("each session needs a date")
        name = str(raw.get("name") or "").strip()
        public_health.check_session_name(engine, name, str(ident) if ident else None)
        sport = raw.get("sport")
        description = str(raw.get("description") or "")
        template = None
        if raw.get("template_id"):
            if description.strip():
                raise ValueError("pass description or template_id, not both")
            method = method or standing_agreements.athlete(
                engine, workout_method.load(engine), data_dir
            )
            if kit is not None:
                method = replace(method, equipment=kit)
            day = _day(raw["date"])
            try:
                built = workout_library.render(
                    str(raw["template_id"]),
                    language,
                    method,
                    on=day,
                    limits=limits.exercise_rules(in_force, day),
                    **(raw.get("template_params") or {}),
                )
            except TypeError as exc:
                raise ValueError(str(exc)) from exc
            description = built["text"]
            name = name or built["name"]
            sport = sport or built["type"]
            template = workout_rerender.stamp(built, method, language)
        elif not description.strip():
            raise ValueError("each session needs a description or a template_id")
        if not name:
            raise ValueError("each session needs a name")
        self_contained.refuse(description)
        items.append(
            {
                "id": str(ident) if ident else None,
                "date": _day(raw["date"]),
                "name": name,
                "sport": sport,
                "description": description,
                "slot": raw.get("slot"),
                "template": template,
                "layer": plan_model.SEASON,
            }
        )
    week_items = []
    for raw in weeks or []:
        if not isinstance(raw, dict) or not raw.get("monday"):
            raise ValueError("each week needs its monday")
        week_items.append(
            {"monday": _day(raw["monday"], "monday")}
            | {k: raw[k] for k in ("note", "phase", "kind", "hours") if k in raw}
        )
    target_items = []
    for raw in targets or []:
        if not isinstance(raw, dict) or not raw.get("monday") or not raw.get("sport"):
            raise ValueError("each target needs its monday and sport")
        target_items.append(
            {"monday": _day(raw["monday"], "monday"), "sport": raw["sport"]}
            | {k: raw.get(k) for k in ("time_s", "distance_m", "load")}
        )
    return items, week_items, target_items


# --- storing ------------------------------------------------------------------------------------


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


def _stored_item(item: dict[str, Any]) -> dict[str, Any]:
    """An item as the concept keeps it (JSON): dates as text."""
    return {k: _iso(v) for k, v in item.items()}


def _row(row: Any) -> dict[str, Any]:
    data = dict(row)
    for key in ("start", "end", "created_at", "updated_at", "submitted_at"):
        data[key] = data[key].isoformat() if data.get(key) else None
    items = data.get("items") or _empty_items()
    data["counts"] = {k: len(items.get(k) or []) for k in ("weeks", "targets", "sessions")}
    return data


def get(engine: Engine, concept_id: int) -> dict[str, Any]:
    """One concept as stored: range, request, choices, status and the items written."""
    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_concept).where(plan_concept.c.id == int(concept_id)))
            .mappings()
            .first()
        )
    if row is None:
        raise LookupError(f"no concept {concept_id}")
    return _row(row)


def listing(engine: Engine, status: str | None = OPEN, limit: int = 20) -> list[dict[str, Any]]:
    """Concepts, newest first, without their items (``get`` has those)."""
    query = select(plan_concept).order_by(plan_concept.c.id.desc())
    if status:
        if status not in STATUSES:
            raise ConceptError(f"status is one of {', '.join(STATUSES)}")
        query = query.where(plan_concept.c.status == status)
    with engine.connect() as conn:
        rows = conn.execute(query.limit(max(1, min(int(limit), 100)))).mappings().all()
    out = []
    for r in rows:
        data = _row(r)
        data.pop("items")
        out.append(data)
    return out


# --- the athlete's own message behind a request --------------------------------------------------


Message = tuple[str, datetime]  # (text, when he wrote or last changed it)


def _comment_text(engine: Engine, number: int) -> Message | None:
    """The athlete's own comment on a change (``author`` user), else None."""
    from vibesynergy.store.schema import change_comment

    with engine.connect() as conn:
        row = conn.execute(
            select(change_comment.c.text, change_comment.c.at).where(
                change_comment.c.id == number, change_comment.c.author == "user"
            )
        ).first()
    return None if row is None else (row.text, row.at)


def _reply_text(engine: Engine, number: int) -> Message | None:
    """The athlete's own reply in the coach feed (``author`` user), else None."""
    from vibesynergy.store.schema import coach_reply

    with engine.connect() as conn:
        row = conn.execute(
            select(coach_reply.c.text, coach_reply.c.at, coach_reply.c.updated_at).where(
                coach_reply.c.id == number, coach_reply.c.author == "user"
            )
        ).first()
    return None if row is None else (row.text, row.updated_at or row.at)


def _chat_text(engine: Engine, number: int) -> Message | None:
    """The athlete's own message in the chat with the AI coach (#382, role ``user``), else
    None."""
    from vibesynergy.store.schema import chat_message

    with engine.connect() as conn:
        row = conn.execute(
            select(chat_message.c.text, chat_message.c.created_at).where(
                chat_message.c.id == number, chat_message.c.role == "user"
            )
        ).first()
    return None if row is None else (row.text, row.created_at)


# How each kind of ``request_ref`` is checked: the message must exist and be the athlete's
# (a comment, a reply, or his message in the chat with the AI coach, #382).
# Every kind then follows the same two rules for applying at once (``request_usable``):
# the message is at most ``APPROVAL_HOURS`` old, and one message carries one submit.
VERIFY: dict[str, Callable[[Engine, int], Message | None]] = {
    "comment": _comment_text,
    "reply": _reply_text,
    "chat": _chat_text,
}
REF_KINDS = ("comment", "reply", "chat")


def _ref(value: Any) -> str | None:
    text = "".join(str(value or "").split())
    if not text:
        return None
    kind, _, number = text.partition(":")
    if kind not in REF_KINDS or not number.isdigit():
        raise ConceptError(
            "request_ref points at the athlete's own message: comment:<id>, reply:<id> or "
            f"chat:<id>, got {value!r}"
        )
    return f"{kind}:{int(number)}"


def request_message(engine: Engine, ref: str | None) -> dict[str, Any] | None:
    """The athlete's own message a ``request_ref`` points at, checked: ``{"ref", "text"}``
    when it exists and he wrote it; None when it cannot be checked or is not his."""
    if not ref:
        return None
    kind, _, number = ref.partition(":")
    check = VERIFY.get(kind)
    if check is None or not number.isdigit():
        return None
    found = check(engine, int(number))
    if found is None:
        return None
    return {"ref": ref, "text": " ".join(str(found[0]).split()), "at": found[1]}


REQUEST_USED = "plan.request_ref.used"


def _ref_used(conn: Any, ref: str) -> bool:
    return (
        conn.execute(
            select(audit_log.c.id).where(
                audit_log.c.action == REQUEST_USED, audit_log.c.target == ref
            )
        ).first()
        is not None
    )


def use_request(engine: Engine, ref: str | None, *, author: str, concept_id: int) -> bool:
    """Mark the athlete's message behind ``ref`` as used, so no later submit rests on it
    (one message, one change). Idempotent: False when it was used already or there is no
    ref."""
    if not ref:
        return False
    with engine.begin() as conn:
        if _ref_used(conn, ref):
            return False
        conn.execute(
            audit_log.insert().values(
                at=utc_now(),
                actor="portal",
                action=REQUEST_USED,
                author=author,
                target=ref,
                detail={"concept": int(concept_id)},
            )
        )
    return True


def request_usable(engine: Engine, ref: str | None) -> str | None:
    """Why the athlete's message behind ``ref`` cannot carry a submit at once, or None when
    it can: it must be his and checkable, at most ``APPROVAL_HOURS`` old (the window of an
    approval: an old ask is no ask), and not used by an earlier submit (one message, one
    change, as an approval)."""
    from vibesynergy.query.plan_proposals import APPROVAL_HOURS

    message = request_message(engine, ref)
    if message is None or ref is None:
        return "request_ref is not a message of the athlete that can be checked"
    if message["at"] is None or message["at"] < utc_now() - timedelta(hours=APPROVAL_HOURS):
        return f"request_ref {ref} is older than {APPROVAL_HOURS} hours"
    with engine.connect() as conn:
        if _ref_used(conn, ref):
            return f"request_ref {ref} already carried another submit"
    return None


# --- opening ------------------------------------------------------------------------------------


def _snapshot(engine: Engine, plan_id: str, first: date, last: date) -> dict[str, Any]:
    """What the stored plan has in the range now: planned session ids, week numbers and
    targets (``[week, sport]``). A submit leaves what was added later alone."""
    monday = _monday(first)
    with engine.connect() as conn:
        sessions = [
            r[0]
            for r in conn.execute(
                select(plan_session.c.id).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.date >= first,
                    plan_session.c.date <= last,
                )
            )
        ]
        weeks = [
            r[0]
            for r in conn.execute(
                select(plan_week.c.n).where(
                    plan_week.c.plan_id == plan_id,
                    plan_week.c.monday >= monday,
                    plan_week.c.monday <= last,
                )
            )
        ]
        targets = [
            [r[0], r[1]]
            for r in conn.execute(
                select(plan_target.c.week, plan_target.c.sport).where(
                    plan_target.c.plan_id == plan_id, plan_target.c.week.in_(weeks or [-1])
                )
            )
        ]
    return {"sessions": sorted(sessions), "weeks": sorted(weeks), "targets": sorted(targets)}


def open_concept(
    engine: Engine,
    *,
    start: Any,
    end: Any,
    author: str,
    today: date,
    title: str = "",
    request: str | None = None,
    request_ref: str | None = None,
    choices: dict[str, Any] | None = None,
    base: str = STORED,
) -> dict[str, Any]:
    """A new concept for ``start``..``end`` (days after today). ``request``: what was
    asked; ``request_ref``: the athlete's own message it rests on (``comment:<id>``,
    ``reply:<id>``, ``chat:<id>``; the message must exist and be his, and gives the
    request's words when ``request`` is empty); ``choices``: the preset choices of the
    request, as given. Without a plan the concept makes the first one when it is submitted."""
    import json

    first, last = _day(start, "start"), _day(end, "end")
    if last < first:
        raise ConceptError("end comes before start")
    if last <= today:
        raise ConceptError("a concept is about days after today")
    if (last - first).days > MAX_DAYS:
        raise ConceptError(f"a concept covers at most {MAX_DAYS} days")
    if base not in (STORED, EMPTY):
        raise ConceptError(f"start_from is {STORED} or {EMPTY}")
    if choices is not None and not isinstance(choices, dict):
        raise ConceptError("choices is an object")
    if choices is not None and len(json.dumps(choices, default=str)) > CHOICES_LIMIT:
        raise ConceptError(f"choices are at most {CHOICES_LIMIT} characters as JSON")
    ref = _ref(request_ref)
    words = " ".join(str(request or "").split())[:REQUEST_LIMIT] or None
    if ref and ref.partition(":")[0] in VERIFY:
        message = request_message(engine, ref)
        if message is None:
            raise ConceptError(f"request_ref {ref}: there is no such message from the athlete")
        words = words or message["text"][:REQUEST_LIMIT]
    label = " ".join(str(title or "").split())[:TITLE_LIMIT] or (
        f"Concept {first.isoformat()} to {last.isoformat()}"
    )
    plan_id = plan_model.current_plan_id(engine)
    version: int | None = None
    snapshot: dict[str, Any] = {"sessions": [], "weeks": [], "targets": []}
    if plan_id:
        with engine.connect() as conn:
            version = conn.execute(
                select(plan.c.current_version).where(plan.c.id == plan_id)
            ).scalar()
        snapshot = _snapshot(engine, plan_id, first, last)
    else:
        plan_id = FIRST_PLAN_ID  # made by the submit, in the revision's transaction
    now = utc_now()
    with engine.begin() as conn:
        count = len(
            conn.execute(select(plan_concept.c.id).where(plan_concept.c.status == OPEN)).all()
        )
        if count >= MAX_OPEN:
            raise ConceptError(f"at most {MAX_OPEN} open concepts: submit or discard one first")
        ident = conn.execute(
            insert(plan_concept)
            .values(
                plan_id=plan_id,
                start=first,
                end=last,
                status=OPEN,
                base=base,
                title=label,
                request=words,
                request_ref=ref,
                plan_version=version,
                snapshot=snapshot,
                choices=choices,
                items=_empty_items(),
                author=author,
                created_at=now,
                updated_at=now,
            )
            .returning(plan_concept.c.id)
        ).scalar_one()
    return get(engine, int(ident))


def _plan_exists(engine: Engine, plan_id: str) -> bool:
    with engine.connect() as conn:
        return conn.execute(select(plan.c.id).where(plan.c.id == plan_id)).first() is not None


def _new_plan(engine: Engine, concept: dict[str, Any]) -> dict[str, Any] | None:
    """The first plan a concept makes when it is submitted (no plan yet), else None."""
    if _plan_exists(engine, concept["plan_id"]):
        return None
    return {
        "name": FIRST_PLAN_NAME,
        "start": date.fromisoformat(concept["start"]),
        "end": date.fromisoformat(concept["end"]),
    }


def _open(
    engine: Engine, concept_id: int, *, author: str | None = None, own: bool = True
) -> dict[str, Any]:
    """An open concept of the current plan (or of the first plan it makes). ``author``
    and ``own``: who changes it; only its author or the athlete's own agent may."""
    found = get(engine, concept_id)
    if found["status"] != OPEN:
        raise ConceptError(f"concept {concept_id} is {found['status']}: it is not changed")
    current = plan_model.current_plan_id(engine)
    if current != found["plan_id"] and not (current is None and found["plan_version"] is None):
        raise ConceptError(f"concept {concept_id} belongs to a plan that is no longer current")
    if not own and author is not None and author != found["author"]:
        raise ConceptError(
            f"concept {concept_id} was opened by another AI session: only that session or "
            "the athlete's own agent changes it. Open your own concept instead."
        )
    return found


def _stored_sessions(engine: Engine, plan_id: str, ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    with engine.connect() as conn:
        return {
            r["id"]: dict(r)
            for r in conn.execute(
                select(plan_session.c.id, plan_session.c.date, plan_session.c.status).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id.in_(ids)
                )
            ).mappings()
        }


def _past_session(day: date | None, stored: dict[str, Any] | None, today: date) -> bool:
    return (day is not None and day <= today) or (stored is not None and stored["date"] <= today)


def _ended(monday: date, today: date) -> bool:
    return monday + timedelta(days=6) < today


def write(
    engine: Engine,
    concept_id: int,
    *,
    today: date,
    horizon_end: date,
    sessions: list[dict[str, Any]] | None = None,
    weeks: list[dict[str, Any]] | None = None,
    targets: list[dict[str, Any]] | None = None,
    drop: list[dict[str, Any]] | None = None,
    author: str | None = None,
    own: bool = True,
    language: str = "nl",
    data_dir: Any = None,
) -> dict[str, Any]:
    """Weeks, targets and sessions into a concept (the shapes of ``parse_items``). A week's
    fields add to what the concept has for that week; a target or session replaces the
    concept's one with the same week and sport or id. A new session gets its id here, so a
    later write can change or take it out. Every item lies in the concept's range and after
    today. ``drop``: forget the concept's own change to a session (``session_id``), a week
    (``monday``) or a target (``monday`` and ``sport``): the stored plan stays as it is
    there. The whole concept is checked as the revision would check it before it is kept.
    Only the concept's author or the athlete's own agent (``own``) writes into it."""
    found = _open(engine, concept_id, author=author, own=own)
    first, last = date.fromisoformat(found["start"]), date.fromisoformat(found["end"])
    plan_id = found["plan_id"]
    from vibesynergy.query import chat_results

    details = chat_results.form_answers(engine, found).get("details") or {}
    new_sessions, new_weeks, new_targets = parse_items(
        engine,
        sessions=sessions,
        weeks=weeks,
        targets=targets,
        language=language,
        data_dir=data_dir,
        kit=(details.get("settings") or {}).get("equipment"),
    )
    items = found["items"]

    def inside(day: date, what: str) -> None:
        if not first - timedelta(days=first.weekday()) <= day <= last:
            raise ConceptError(
                f"{what} {day.isoformat()} is outside the concept "
                f"({found['start']} to {found['end']})"
            )

    week_list = [dict(w) for w in items.get("weeks") or []]
    target_list = [dict(t) for t in items.get("targets") or []]
    session_list = [dict(s) for s in items.get("sessions") or []]
    for raw in drop or []:
        if not isinstance(raw, dict):
            raise ConceptError("each drop is an object")
        if raw.get("session_id"):
            ident = str(raw["session_id"])
            kept = [s for s in session_list if s["id"] != ident]
            if len(kept) == len(session_list):
                raise ConceptError(f"the concept has no change to session {ident!r}")
            session_list = kept
        elif raw.get("monday") and raw.get("sport"):
            key = (_monday(_day(raw["monday"], "monday")).isoformat(), str(raw["sport"]).lower())
            kept = [t for t in target_list if (t["monday"], t["sport"]) != key]
            if len(kept) == len(target_list):
                raise ConceptError(f"the concept has no target for {key[1]} in week {key[0]}")
            target_list = kept
        elif raw.get("monday"):
            monday = _monday(_day(raw["monday"], "monday")).isoformat()
            kept = [w for w in week_list if w["monday"] != monday]
            if len(kept) == len(week_list):
                raise ConceptError(f"the concept has no change to the week of {monday}")
            week_list = kept
        else:
            raise ConceptError('a drop is {"session_id"}, {"monday"} or {"monday", "sport"}')
    by_monday = {w["monday"]: w for w in week_list}
    for item in new_weeks:
        monday = _monday(item["monday"])
        inside(monday, "the week of")
        if _ended(monday, today):
            raise ConceptError(f"the week of {monday.isoformat()} has ended: never changed")
        stored = by_monday.get(monday.isoformat())
        if stored is None:
            stored = {"monday": monday.isoformat()}
            by_monday[monday.isoformat()] = stored
            week_list.append(stored)
        stored.update({k: v for k, v in item.items() if k != "monday"})
    for item in new_targets:
        monday = _monday(item["monday"])
        inside(monday, "the week of")
        if _ended(monday, today):
            raise ConceptError(f"the week of {monday.isoformat()} has ended: never changed")
        key = (monday.isoformat(), str(item["sport"]).strip().lower())
        target_list = [t for t in target_list if (t["monday"], t["sport"]) != key]
        target_list.append(_stored_item({**item, "monday": monday, "sport": key[1]}))
    stored_rows = _stored_sessions(
        engine, plan_id, [str(i["id"]) for i in new_sessions if i.get("id")]
    )
    for item in new_sessions:
        ident = item.get("id")
        if _past_session(item.get("date"), stored_rows.get(ident or ""), today):
            raise ConceptError(f"session {ident or item['date']} is on or before today")
        if item.get("remove"):
            mine = any(s["id"] == ident and not s.get("remove") for s in session_list)
            session_list = [s for s in session_list if s["id"] != ident]
            if ident in stored_rows:
                session_list.append({"id": ident, "remove": True})
            elif not mine:
                raise ConceptError(f"no session {ident!r} in the plan or the concept")
            continue
        inside(item["date"], "the session on")
        ident, _ = plan_model.session_row(
            engine,
            plan_id=plan_id,
            session_id=item.get("id"),
            day=item["date"],
            name=item["name"],
            sport=item.get("sport"),
            description=item["description"],
            slot=item.get("slot"),
            template=item.get("template"),
            layer=item.get("layer"),
        )
        session_list = [s for s in session_list if s["id"] != ident]
        session_list.append(_stored_item({**item, "id": ident}))
    updated = {"weeks": week_list, "targets": target_list, "sessions": session_list}
    # The whole concept as the revision would be: a session of another plan is said now,
    # not at submit.
    found = {**found, "items": updated}
    inputs = _inputs(engine, found, today)
    diff = _diff(found, engine, inputs, today=today, horizon_end=horizon_end)
    with engine.begin() as conn:
        conn.execute(
            update(plan_concept)
            .where(plan_concept.c.id == int(concept_id))
            .values(items=updated, updated_at=utc_now())
        )
    return {
        "concept": {k: v for k, v in get(engine, concept_id).items() if k != "items"},
        "counts": diff["counts"],
        "weeks": diff["weeks"],
        "left_out": inputs["left_out"],
    }


# --- the concept as a revision ------------------------------------------------------------------


def _range_rows(engine: Engine, concept: dict[str, Any], today: date) -> dict[str, Any]:
    """The stored plan of the concept's range that a concept starting empty clears: planned
    sessions after today (and swims left out for want of a pool), and weeks (with their
    targets) that have not started."""
    plan_id = concept["plan_id"]
    first = date.fromisoformat(concept["start"])
    last = date.fromisoformat(concept["end"])
    with engine.connect() as conn:
        sessions = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.date >= max(first, today + timedelta(days=1)),
                    plan_session.c.date <= last,
                )
            ).mappings()
            if r["status"] == "planned" or (r["workout"] or {}).get(plan_revision.LEFT_OUT)
        ]
        weeks = [
            dict(r)
            for r in conn.execute(
                select(plan_week).where(
                    plan_week.c.plan_id == plan_id,
                    plan_week.c.monday >= _monday(first),
                    plan_week.c.monday > today,
                    plan_week.c.monday <= last,
                )
            ).mappings()
        ]
        targets = [
            dict(r)
            for r in conn.execute(
                select(plan_target).where(
                    plan_target.c.plan_id == plan_id,
                    plan_target.c.week.in_([w["n"] for w in weeks] or [-1]),
                )
            ).mappings()
        ]
    return {"sessions": sessions, "weeks": weeks, "targets": targets}


def _inputs(engine: Engine, concept: dict[str, Any], today: date) -> dict[str, Any]:
    """The concept's items as ``plan_revision.apply`` takes them (``weeks``, ``targets``,
    ``sessions``), with ``left_out``: items that moved into the past since they were
    written (a session on or before today, a week that ended), and ``kept``: for a concept
    that starts empty, the stored rows of its range it leaves alone because they were added
    after it was opened.

    Starting empty (``base`` empty) means, for the range: every planned session after today
    the concept does not write is taken out; every week that has not started gets exactly
    the concept's fields (the rest cleared); every target of those weeks the concept does
    not write is taken out. Agreements, the athlete's own sessions and what was added after
    the concept was opened stay."""
    items = concept["items"]
    left_out: list[dict[str, Any]] = []
    weeks: list[dict[str, Any]] = []
    for w in items.get("weeks") or []:
        monday = date.fromisoformat(w["monday"])
        if _ended(monday, today):
            left_out.append({"kind": "week", "monday": w["monday"], "why": "the week has ended"})
            continue
        weeks.append({**w, "monday": monday})
    targets: list[dict[str, Any]] = []
    for t in items.get("targets") or []:
        monday = date.fromisoformat(t["monday"])
        if _ended(monday, today):
            left_out.append(
                {
                    "kind": "target",
                    "monday": t["monday"],
                    "sport": t["sport"],
                    "why": "the week has ended",
                }
            )
            continue
        targets.append({**t, "monday": monday})
    raw_sessions = items.get("sessions") or []
    stored = _stored_sessions(engine, concept["plan_id"], [str(s["id"]) for s in raw_sessions])
    sessions: list[dict[str, Any]] = []
    for s in raw_sessions:
        day = None if s.get("remove") else date.fromisoformat(s["date"])
        if _past_session(day, stored.get(s["id"]), today):
            left_out.append(
                {
                    "kind": "session",
                    "id": s["id"],
                    "date": (day or stored[s["id"]]["date"]).isoformat(),
                    "why": "on or before today",
                }
            )
            continue
        if s.get("remove"):
            sessions.append(s)
        else:
            sessions.append({**s, "date": day, "origin": plan_model.CONCEPT})
    kept: list[dict[str, Any]] = []
    if concept["base"] == EMPTY:
        _empty_base(engine, concept, today, raw_sessions, weeks, targets, sessions, kept)
    return {
        "weeks": weeks,
        "targets": targets,
        "sessions": sessions,
        "left_out": left_out,
        "kept": kept,
    }


def _empty_base(
    engine: Engine,
    concept: dict[str, Any],
    today: date,
    raw_sessions: list[dict[str, Any]],
    weeks: list[dict[str, Any]],
    targets: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    kept: list[dict[str, Any]],
) -> None:
    """What starting empty adds to the inputs (see ``_inputs``), in place."""
    snapshot = concept.get("snapshot") or {}
    at_open_sessions = set(snapshot.get("sessions") or [])
    at_open_weeks = set(snapshot.get("weeks") or [])
    at_open_targets = {tuple(t) for t in snapshot.get("targets") or []}
    rows = _range_rows(engine, concept, today)
    is_agreed, methods = _ownership(engine, concept["plan_id"])
    mentioned = {s["id"] for s in raw_sessions}
    for r in rows["sessions"]:
        if r["status"] != "planned":
            # A swim left out for want of a pool (#256): it does not come back in the new plan.
            if r["id"] not in mentioned:
                sessions.append({"id": r["id"], "remove": True})
            continue
        if r["id"] in mentioned or _protected_session(engine, r, is_agreed, methods):
            continue
        if r["id"] not in at_open_sessions:
            kept.append(
                {
                    "kind": "session",
                    "id": r["id"],
                    "date": r["date"].isoformat(),
                    "name": r["name"],
                    "why": "added after the concept was opened",
                }
            )
            continue
        sessions.append({"id": r["id"], "remove": True})
    written_weeks = {w["monday"]: w for w in weeks}
    written_targets = {(_monday(t["monday"]), str(t["sport"]).lower()) for t in targets}
    cleared = dict.fromkeys(("phase", "kind", "hours", "note"))
    open_weeks: dict[int, date] = {}
    for r in rows["weeks"]:
        if is_agreed(r["version"], "week", r["monday"].isoformat()):
            continue
        mine = written_weeks.get(r["monday"])
        if r["n"] not in at_open_weeks:
            if mine is not None:
                continue  # the concept writes it: changed_since_open says so
            kept.append(
                {
                    "kind": "week",
                    "week": r["n"],
                    "monday": r["monday"].isoformat(),
                    "why": "added after the concept was opened",
                }
            )
            continue
        open_weeks[r["n"]] = r["monday"]
        if mine is None:
            weeks.append({"monday": r["monday"], **cleared})
        else:
            mine.update({k: mine.get(k) for k in cleared})
    for r in rows["targets"]:
        monday = open_weeks.get(r["week"])
        if monday is None or (monday, r["sport"]) in written_targets:
            continue
        if (r["week"], r["sport"]) not in at_open_targets:
            kept.append(
                {
                    "kind": "target",
                    "week": r["week"],
                    "sport": r["sport"],
                    "why": "added after the concept was opened",
                }
            )
            continue
        targets.append({"monday": monday, "sport": r["sport"]})


def _diff(
    concept: dict[str, Any],
    engine: Engine,
    inputs: dict[str, Any],
    *,
    today: date,
    horizon_end: date,
) -> dict[str, Any]:
    new_plan = _new_plan(engine, concept)
    return plan_revision.apply(
        engine,
        reason=concept["title"],
        author=concept["author"],
        cause=_cause(engine, concept),
        today=today,
        horizon_end=horizon_end,
        weeks=inputs["weeks"],
        targets=inputs["targets"],
        sessions=inputs["sessions"],
        plan_id=concept["plan_id"],
        dry_run=True,
        new_plan=new_plan,
    )


def _cause(engine: Engine, concept: dict[str, Any]) -> dict[str, Any]:
    cause: dict[str, Any] = {"kind": "build", "concept": concept["id"]}
    if concept.get("request"):
        cause["text"] = concept["request"][:300]
    if request_message(engine, concept.get("request_ref")) is not None:
        # The entry says "You asked for it" with the reference, as for other requests.
        cause["requested_by_athlete"] = True
        cause["request_ref"] = concept["request_ref"]
    return cause


def changed_since_open(
    engine: Engine, concept: dict[str, Any], changes: dict[str, list], kept: list[dict]
) -> list[dict[str, Any]]:
    """What changed in the stored plan of the range after the concept was opened and what
    the submit does with it: ``overwritten`` (the concept writes it), ``removed`` (the
    concept takes it out) or ``kept`` (added after opening; a concept that starts empty
    leaves it). To inform: the submit goes ahead either way."""
    since = concept.get("plan_version") or 0
    plan_id = concept["plan_id"]
    out: list[dict[str, Any]] = []
    with engine.connect() as conn:
        week_rows = {
            r["n"]: r["version"]
            for r in conn.execute(
                select(plan_week.c.n, plan_week.c.version).where(plan_week.c.plan_id == plan_id)
            ).mappings()
        }
        target_rows = {
            (r["week"], r["sport"]): r["version"]
            for r in conn.execute(
                select(plan_target.c.week, plan_target.c.sport, plan_target.c.version).where(
                    plan_target.c.plan_id == plan_id
                )
            ).mappings()
        }
        ids = [str(s["id"]) for s in changes.get("sessions") or []]
        session_rows = {
            r["id"]: r["version"]
            for r in conn.execute(
                select(plan_session.c.id, plan_session.c.version).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id.in_(ids or [""])
                )
            ).mappings()
        }
    for item in changes.get("weeks") or []:
        if (week_rows.get(item["week"]) or 0) > since:
            out.append(
                {
                    "kind": "week",
                    "week": item["week"],
                    "monday": item["monday"],
                    "effect": "overwritten",
                }
            )
    for item in changes.get("targets") or []:
        if (target_rows.get((item["week"], item["sport"])) or 0) > since:
            out.append(
                {
                    "kind": "target",
                    "week": item["week"],
                    "sport": item["sport"],
                    "effect": "removed" if item["after"] is None else "overwritten",
                }
            )
    for item in changes.get("sessions") or []:
        if (session_rows.get(item["id"]) or 0) > since:
            before = item["before"] or {}
            after = item["after"]
            gone = after is None or after.get("status") != "planned"
            out.append(
                {
                    "kind": "session",
                    "id": item["id"],
                    "date": before.get("date"),
                    "name": before.get("name"),
                    "effect": "removed" if gone else "overwritten",
                }
            )
    out += [{**k, "effect": "kept"} for k in kept]
    return out


def _ownership(engine: Engine, plan_id: str) -> tuple[Callable[..., bool], list[Any]]:
    from vibesynergy.query import plan_builder, workout_method

    return plan_builder.agreed_on(engine, plan_id), workout_method.versions(engine)


def _protected_session(
    engine: Engine, row: dict[str, Any], is_agreed: Callable[..., bool], methods: list[Any]
) -> str | None:
    """Why a stored session changes only through a proposal, or None: it carries an
    agreement, or it is the athlete's own (not from a template, not written by an AI
    session through a concept)."""
    from vibesynergy.query import plan_builder

    if is_agreed(row["version"], "session", row["id"]):
        return "agreement"
    if row["status"] == "planned" and plan_builder._hand_made(  # pyright: ignore[reportPrivateUsage]
        engine, row, methods
    ):
        return "own_session"
    return None


def ownership(engine: Engine, plan_id: str, changes: dict[str, list]) -> list[dict[str, Any]]:
    """The changes that touch an agreement or the athlete's own session (the plan builder's
    rule): weeks and targets of a week that carries an agreement, and stored sessions that
    carry one or that the athlete made. Each with ``kind``, its key and ``why``."""
    is_agreed, methods = _ownership(engine, plan_id)
    with engine.connect() as conn:
        weeks = {
            r.n
            for r in conn.execute(select(plan_week).where(plan_week.c.plan_id == plan_id))
            if is_agreed(r.version, "week", r.monday.isoformat())
        }
        ids = [str(s["id"]) for s in changes.get("sessions") or []]
        rows = {
            r["id"]: dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id.in_(ids or [""])
                )
            ).mappings()
        }
    out: list[dict[str, Any]] = []
    for item in changes.get("weeks") or []:
        if item["week"] in weeks:
            out.append({"kind": "weeks", "week": item["week"], "why": "agreement"})
    for item in changes.get("targets") or []:
        if item["week"] in weeks:
            out.append(
                {
                    "kind": "targets",
                    "week": item["week"],
                    "sport": item["sport"],
                    "why": "agreement",
                }
            )
    for item in changes.get("sessions") or []:
        row = rows.get(item["id"])
        why = _protected_session(engine, row, is_agreed, methods) if row else None
        if why:
            out.append({"kind": "sessions", "id": item["id"], "why": why})
    return out


def _key(entry: dict[str, Any]) -> tuple[Any, ...]:
    if entry["kind"] == "sessions":
        return ("sessions", entry["id"])
    if entry["kind"] == "targets":
        return ("targets", entry["week"], entry["sport"])
    return ("weeks", entry["week"])


def _item_key(kind: str, item: dict[str, Any]) -> tuple[Any, ...]:
    if kind == "sessions":
        return ("sessions", item["id"])
    if kind == "targets":
        return ("targets", item["week"], item["sport"])
    return ("weeks", item["week"])


def _range_plan(
    engine: Engine, concept: dict[str, Any], changes: dict[str, list]
) -> list[dict[str, Any]]:
    """The plan of the concept's range as it would be once applied: per week its phase,
    kind, hours and note, and its planned sessions."""
    first = _monday(date.fromisoformat(concept["start"]))
    last = date.fromisoformat(concept["end"])
    with engine.connect() as conn:
        week_rows = [
            dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == concept["plan_id"])
            ).mappings()
        ]
        session_rows = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == concept["plan_id"],
                    plan_session.c.status == "planned",
                    plan_session.c.date >= first,
                    plan_session.c.date <= last,
                )
            ).mappings()
        ]
    week_rows, session_rows = plan_revision.overlay(week_rows, session_rows, changes)
    by_monday: dict[date, dict[str, Any]] = {}
    for w in week_rows:
        if first <= w["monday"] <= last:
            by_monday[w["monday"]] = {
                "week": w["n"],
                "monday": w["monday"].isoformat(),
                **{k: w.get(k) for k in ("phase", "kind", "hours", "note")},
                "sessions": [],
            }
    for s in session_rows:
        if not first <= s["date"] <= last:
            continue
        monday = _monday(s["date"])
        week = by_monday.setdefault(
            monday, {"week": None, "monday": monday.isoformat(), "sessions": []}
        )
        week["sessions"].append(
            {
                "id": s["id"],
                "date": s["date"].isoformat(),
                "name": s.get("name"),
                "sport": s.get("sport"),
                "minutes": round((s.get("duration_s") or 0) / 60),
            }
        )
    return [by_monday[k] for k in sorted(by_monday)]


def preview(
    engine: Engine, concept_id: int, *, today: date, horizon_end: date, full: bool = False
) -> dict[str, Any]:
    """The concept as the revision it would be: per week before and after, the counts, the
    flags its entry would carry, the changes that touch agreements or the athlete's own
    sessions (``ownership``), what changed in the plan since the concept was opened
    (``changed_since_open``), the items left out because they moved into the past
    (``left_out``), what would break a part of the plan so that it is refused (``faults``,
    ``plan_guard``), and the plan of the range as it would be (``plan``). ``full``: every
    change with its state before and after too. Nothing is written."""
    found = get(engine, concept_id)
    out: dict[str, Any] = {"concept": {k: v for k, v in found.items() if k != "items"}}
    out["concept"]["items"] = found["items"]
    if found["status"] != OPEN:
        return out
    inputs = _inputs(engine, found, today)
    diff = _diff(found, engine, inputs, today=today, horizon_end=horizon_end)
    out.update(
        counts=diff["counts"],
        weeks=diff["weeks"],
        flags=diff["flags"],
        faults=diff["faults"],
        ownership=ownership(engine, found["plan_id"], diff["changes"]),
        changed_since_open=changed_since_open(engine, found, diff["changes"], inputs["kept"]),
        left_out=inputs["left_out"],
        first_plan=_new_plan(engine, found) is not None,
        plan=_range_plan(engine, found, diff["changes"]),
    )
    if full:
        out["changes"] = diff["changes"]
    return out


def check(
    engine: Engine, data_dir: Any, concept_id: int, *, today: date, horizon_end: date
) -> dict[str, Any]:
    """The plan checks on the plan as it would be once the concept is applied, in the
    concept's weeks (and season-wide): findings to weigh. ``refused`` says why the plan would
    not take the concept as it is (``plan_guard``, ``plan_goal``), None when it would."""
    from vibesynergy.query import plan_checks

    found = _open(engine, concept_id)
    inputs = _inputs(engine, found, today)
    diff = _diff(found, engine, inputs, today=today, horizon_end=horizon_end)
    out = plan_checks.concept(
        engine,
        data_dir,
        diff["changes"],
        start=date.fromisoformat(found["start"]),
        end=date.fromisoformat(found["end"]),
        plan_id=found["plan_id"],
        new_plan=_new_plan(engine, found),
    )
    marks = (found.get("result") or {}).get("marks") or {}
    findings = _annotate(out.get("findings") or [], marks)
    keys = {f["key"] for f in findings}
    gone = sum(1 for key, m in marks.items() if m.get("status") == FIXED and key not in keys)
    return {
        "concept_id": int(concept_id),
        "counts_changed": diff["counts"],
        "left_out": inputs["left_out"],
        **out,
        "refused": _refusal(engine, data_dir, found, diff, today),
        "findings": findings,
        "fixed": gone,
        "verdict": verdict(findings),
    }


# --- what the AI coach did with each finding, and the verdict (#465) --------------------------
#
# A finding gets a ``key`` (its check and place). The AI coach marks what it did with it:
# ``fixed`` (the concept was changed; a finding that still shows stays open), ``accepted``
# (it stands, with a one-line reason) or ``asked`` (a real choice for the athlete, asked as a
# question). The marks live in the concept's ``result`` JSON, never in its version: marking
# changes nothing the athlete would see in the plan. The verdict is derived from them and
# decides nothing: it only tells the card what to lead with.
OPEN_FINDING, FIXED, ACCEPTED, ASKED = "open", "fixed", "accepted", "asked"
MARK_STATUSES = (FIXED, ACCEPTED, ASKED)
MAX_QUESTIONS = 3  # real choices for the athlete at once, so the chat stays short
REASON_LIMIT = 300
READY, CHOICES, WORKING, NEEDS_LOOK = "ready", "choices", "working", "needs_look"


def changes(
    engine: Engine, concept_id: int, *, today: date, horizon_end: date
) -> dict[str, list[dict[str, Any]]]:
    """What the open concept would change in the stored plan now, each item with its state
    ``before`` and ``after``."""
    found = _open(engine, concept_id)
    inputs = _inputs(engine, found, today)
    return _diff(found, engine, inputs, today=today, horizon_end=horizon_end)["changes"]


def finding_key(finding: dict[str, Any]) -> str:
    """A short stable key of a finding: its check and where it is."""
    import hashlib
    import json

    body = json.dumps([finding.get("id"), finding.get("where")], sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()[:10]


def _annotate(findings: list[dict[str, Any]], marks: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for f in findings:
        key = finding_key(f)
        mark = marks.get(key) or {}
        status = mark.get("status") if mark.get("status") in (ACCEPTED, ASKED) else OPEN_FINDING
        item = {**f, "key": key, "status": status}
        for field in ("reason", "question"):
            if status != OPEN_FINDING and mark.get(field):
                item[field] = mark[field]
        out.append(item)
    return out


def verdict(findings: list[dict[str, Any]] | None, *, shown: bool = False) -> dict[str, Any]:
    """What the concept's card leads with, from the findings as ``check`` marks them:
    ``ready`` (nothing open), ``choices`` (``choices``: the questions for the athlete) or,
    while a finding is still open, ``working`` (the AI coach is on it) or, once the concept
    is shown (``shown``), ``needs_look`` with the open findings in ``reasons``. Code only
    counts; it decides and blocks nothing."""
    items = findings or []
    open_ones = [f for f in items if f.get("status", OPEN_FINDING) == OPEN_FINDING]
    questions = {f.get("question") or f.get("key") for f in items if f.get("status") == ASKED}
    out: dict[str, Any] = {"state": READY, "choices": len(questions)}
    if open_ones:
        out["state"] = NEEDS_LOOK if shown else WORKING
        out["reasons"] = [f.get("found") for f in open_ones[:3]]
        out["open"] = len(open_ones)
    elif questions:
        out["state"] = CHOICES
    return out


def mark(
    engine: Engine,
    data_dir: Any,
    concept_id: int,
    marks: list[dict[str, Any]],
    *,
    today: date,
    horizon_end: date,
    author: str | None = None,
    own: bool = True,
) -> dict[str, Any]:
    """Record what the AI coach did with findings: each ``{"key", "status", "reason"?,
    "question"?}`` with status ``fixed``, ``accepted`` (a reason is required) or ``asked``
    (``question``: the same text for findings one question settles). At most
    ``MAX_QUESTIONS`` questions are open at once. Returns the check as it stands now."""
    found = _open(engine, concept_id, author=author, own=own)
    now = check(engine, data_dir, concept_id, today=today, horizon_end=horizon_end)
    current = {f["key"] for f in now["findings"]}
    stored = dict((found.get("result") or {}).get("marks") or {})
    for entry in marks or []:
        if not isinstance(entry, dict):
            raise ConceptError("each mark is an object with key and status")
        key, status = str(entry.get("key") or ""), entry.get("status")
        reason = str(entry.get("reason") or "").strip()[:REASON_LIMIT]
        question = str(entry.get("question") or "").strip()[:REASON_LIMIT]
        if status not in MARK_STATUSES:
            raise ConceptError(f"status is one of {', '.join(MARK_STATUSES)}")
        if not key or (key not in current and status != FIXED):
            raise ConceptError(f"no open finding with key {key!r}: run the check again")
        if status == ACCEPTED and not reason:
            raise ConceptError("accepting a finding needs a one-line reason")
        stored[key] = {
            k: v for k, v in {"status": status, "reason": reason, "question": question}.items() if v
        }
    asked = {
        m.get("question") or key
        for key, m in stored.items()
        if m.get("status") == ASKED and key in current
    }
    if len(asked) > MAX_QUESTIONS:
        raise ConceptError(
            f"at most {MAX_QUESTIONS} questions at once: settle the rest yourself or ask later"
        )
    with engine.begin() as conn:
        conn.execute(
            update(plan_concept)
            .where(plan_concept.c.id == int(concept_id), plan_concept.c.status == OPEN)
            .values(result={**(found.get("result") or {}), "marks": stored})
        )
    return check(engine, data_dir, concept_id, today=today, horizon_end=horizon_end)


def proposal_calls(changes: dict[str, list[dict[str, Any]]]) -> list[tuple[str, dict[str, Any]]]:
    """Changes that need the athlete's own yes, as the plan tool calls that make them
    (``plan_proposals.propose``): each is then a proposal under Waiting for you."""
    out: list[tuple[str, dict[str, Any]]] = []
    for item in changes.get("weeks") or []:
        after = item["after"] or {}
        before = item["before"] or {}
        args: dict[str, Any] = {"week": item["week"]}
        for key in ("phase", "kind", "hours", "note"):
            if after.get(key) != before.get(key):
                args[key] = after.get(key) if key != "note" else (after.get(key) or "")
        out.append(("vibesynergy_plan_week_set", args))
    for item in changes.get("targets") or []:
        after = item["after"] or {}
        out.append(
            (
                "vibesynergy_plan_target_set",
                {"week": item["week"], "sport": item["sport"], **after},
            )
        )
    for item in changes.get("sessions") or []:
        after = item["after"]
        if after is None or after.get("status") != "planned":
            out.append(("vibesynergy_plan_session_skip", {"session_id": item["id"]}))
            continue
        template = (after.get("workout") or {}).get("template")
        out.append(
            (
                "vibesynergy_plan_session_set",
                {
                    "session_id": item["id"],
                    "date": after["date"],
                    "name": after.get("name") or "",
                    "description": strength_fill.unfilled(after),
                    "sport": after.get("sport"),
                    "slot": after.get("slot"),
                    "template": template,
                },
            )
        )
    return out


def _refusal(
    engine: Engine, data_dir: Any, concept: dict[str, Any], diff: dict[str, Any], today: date
) -> str | None:
    """Why ``submit`` would refuse the concept as it is, or None."""
    if diff["faults"]:
        return str(plan_guard.Broken(diff["faults"]))
    try:
        _refuse_half(engine, data_dir, concept, diff["changes"], today)
    except ConceptError as exc:
        return str(exc)
    return None


def _refuse_half(
    engine: Engine, data_dir: Any, concept: dict[str, Any], changes: dict[str, Any], today: date
) -> None:
    """A concept for the season (a first plan, or one that reaches the race) that would not
    hold what the goal asks is not applied (``plan_goal``); a concept for some weeks is."""
    from vibesynergy.query import plan_builder, plan_goal

    if data_dir is None:
        return
    try:
        try:
            season = plan_builder.draft(engine, data_dir, today)
        except plan_builder.Stays:  # no plan from a template: the goal asks its length all the same
            season = plan_builder._season_weeks(engine, data_dir, today)  # pyright: ignore[reportPrivateUsage]
    except ValueError:  # no race: the goal asks no length
        return
    race_week = _monday(date.fromisoformat(season["race_date"]))
    if date.fromisoformat(concept["end"]) < race_week:
        return
    try:
        since = date.fromisoformat(concept["start"])
        plan_goal.refuse(
            engine, concept["plan_id"], season, changes, today=today, since=since, whole=False
        )
    except plan_goal.NotWhole as exc:
        raise ConceptError(str(exc)) from exc


def submit(
    engine: Engine,
    concept_id: int,
    *,
    reason: str,
    author: str,
    today: date,
    horizon_end: date,
    own: bool,
    approval: str | None = None,
    audit: dict[str, Any] | None = None,
    request_ref: str | None = None,
    expected: str | None = None,
    language: str = "nl",
    data_dir: Any = None,
) -> dict[str, Any]:
    """Apply the concept as one plan revision (``plan_revision.apply``: one plan version,
    the feed entry and notice, undo and comments). ``own``: the athlete himself submits, so
    agreements and his own sessions change with it; else their changes are left out of the
    revision and returned under ``held`` as plan tool calls (``proposal_calls``) for the
    caller to store as proposals. Items that moved into the past are left out
    (``left_out``). Without a plan the first one is made in the same transaction.

    The concept is marked submitted with its revision in the revision's own transaction,
    only while it is still open: a second submit of the same concept makes no second
    revision. ``approval`` (a checked approval reference) is taken there too, and ``audit``
    (``{"action", "client_id", "detail"}``) is written there: both only when the revision
    is really applied. ``request_ref`` (an athlete's message that carries this submit,
    ``request_usable``) is recorded as used there as well, once. ``expected``: the
    ``shown_stamp`` of the preview the caller showed; when the concept or the plan is another
    one in that transaction nothing changes (``ConceptChanged``)."""
    if not (reason or "").strip():
        raise ConceptError("a reason is required: why, in a sentence or two for the athlete")
    found = _open(engine, concept_id, author=author, own=own)
    read_at = plan_model.version_now(engine, found["plan_id"])
    seen = version(found)
    if expected is not None:
        shown, _, plan_seen = expected.partition(".")
        if shown != seen:
            raise ConceptChanged(f"concept {concept_id} changed after it was shown")
        if not plan_seen.isdigit() or int(plan_seen) != read_at:
            raise ConceptChanged("the plan changed after this preview was shown: nothing changed")
    inputs = _inputs(engine, found, today)
    diff = _diff(found, engine, inputs, today=today, horizon_end=horizon_end)
    _refuse_half(engine, data_dir, found, diff["changes"], today)
    held_keys = (
        set() if own else {_key(e) for e in ownership(engine, found["plan_id"], diff["changes"])}
    )
    held: dict[str, list[dict[str, Any]]] = {"weeks": [], "targets": [], "sessions": []}
    for kind in ("weeks", "targets", "sessions"):
        for item in diff["changes"][kind]:
            states = [(item[k] or {}).get("status") for k in ("before", "after")]
            if states == [plan_model.SKIPPED] * 2:
                continue  # a swim left out already that will not come back (#256)
            if _item_key(kind, item) in held_keys:
                held[kind].append(item)
    if any(held.values()):  # what waits for the athlete's yes is not in the plan yet
        rest = {k: [i for i in diff["changes"][k] if i not in v] for k, v in held.items()}
        _refuse_half(engine, data_dir, found, {**diff["changes"], **rest}, today)
    held_ids = {i["id"] for i in held["sessions"]}
    held_weeks = {i["monday"] for i in held["weeks"]}
    held_targets = {(i["monday"], i["sport"]) for i in held["targets"]}
    weeks = [w for w in inputs["weeks"] if _monday(w["monday"]).isoformat() not in held_weeks]
    targets = [
        t
        for t in inputs["targets"]
        if (_monday(t["monday"]).isoformat(), str(t["sport"]).strip().lower()) not in held_targets
    ]
    sessions = [s for s in inputs["sessions"] if s["id"] not in held_ids]
    changed = changed_since_open(engine, found, diff["changes"], inputs["kept"])
    base = {
        "held": {k: len(v) for k, v in held.items()},
        "left_out": inputs["left_out"],
        "changed_since_open": changed,
    }

    def mark(conn: Any, revision_id: int | None, result: dict[str, Any]) -> None:
        row = (
            conn.execute(select(plan_concept).where(plan_concept.c.id == int(concept_id)))
            .mappings()
            .first()
        )
        if row is not None and row["status"] == OPEN and version(_row(row)) != seen:
            raise ConceptChanged(f"concept {concept_id} changed meanwhile: nothing changed")
        now = utc_now()
        done = conn.execute(
            update(plan_concept)
            .where(plan_concept.c.id == int(concept_id), plan_concept.c.status == OPEN)
            .values(
                status=SUBMITTED,
                submitted_at=now,
                updated_at=now,
                revision_id=revision_id,
                result=result,
            )
        )
        if done.rowcount != 1:
            raise ConceptError(
                f"concept {concept_id} was submitted or discarded meanwhile: nothing changed"
            )

    def within(conn: Any, revision_id: int) -> None:
        from vibesynergy.query import plan_proposals

        row = conn.execute(
            select(revision_table.c.version, revision_table.c.changes).where(
                revision_table.c.id == revision_id
            )
        ).one()
        counts = plan_revision.change_counts(row.changes)
        mark(
            conn,
            revision_id,
            {"revision": revision_id, "version": row.version, "counts": counts, **base},
        )
        if approval:
            plan_proposals.use_in(conn, approval, author)
        if request_ref:
            if _ref_used(conn, request_ref):
                raise ConceptError(
                    f"request_ref {request_ref} already carried another submit: nothing changed"
                )
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(),
                    actor="mcp",
                    action=REQUEST_USED,
                    author=author,
                    target=request_ref,
                    detail={"concept": int(concept_id), "revision": revision_id},
                )
            )
        if audit:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(),
                    actor="mcp",
                    action=audit["action"],
                    client_id=audit.get("client_id"),
                    author=author,
                    target=f"plan_concept:{int(concept_id)}",
                    detail={**(audit.get("detail") or {}), "revision": revision_id},
                )
            )

    applied = plan_revision.apply(
        engine,
        reason=reason,
        author=author,
        cause=_cause(engine, found),
        today=today,
        horizon_end=horizon_end,
        weeks=weeks,
        targets=targets,
        sessions=sessions,
        plan_id=found["plan_id"],
        new_plan=_new_plan(engine, found),
        read_at=read_at,
        within=within,
        language=language,
    )
    if applied["revision"] is None:  # nothing to change: the concept is done all the same
        with engine.begin() as conn:
            if found["plan_version"] is not None:
                plan_model.hold(conn, found["plan_id"], read_at)
            mark(
                conn,
                None,
                {"revision": None, "version": None, "counts": applied["counts"], **base},
            )
    return {
        "revision": applied["revision"],
        "version": applied["version"],
        "counts": applied["counts"],
        **base,
        "flags": applied["flags"],
        "weeks": applied["weeks"],
        "held_changes": held,
        "held_calls": proposal_calls(held),
    }


def record_proposals(engine: Engine, concept_id: int, proposals: list[dict[str, Any]]) -> None:
    """The proposals made for the held changes, kept with the submitted concept."""
    found = get(engine, concept_id)
    result = {**(found.get("result") or {}), "proposals": proposals}
    with engine.begin() as conn:
        conn.execute(
            update(plan_concept).where(plan_concept.c.id == int(concept_id)).values(result=result)
        )


def discard(
    engine: Engine, concept_id: int, *, author: str | None = None, own: bool = True
) -> dict[str, Any]:
    """Set an open concept aside: it stays listed as discarded and changes nothing. Only
    its author or the athlete's own agent discards it."""
    found = get(engine, concept_id)
    if found["status"] != OPEN:
        raise ConceptError(f"concept {concept_id} is {found['status']}: it is not changed")
    if not own and author is not None and author != found["author"]:
        raise ConceptError(
            f"concept {concept_id} was opened by another AI session: only that session or "
            "the athlete's own agent discards it."
        )
    with engine.begin() as conn:
        conn.execute(
            update(plan_concept)
            .where(plan_concept.c.id == int(concept_id), plan_concept.c.status == OPEN)
            .values(status=DISCARDED, updated_at=utc_now())
        )
    found = get(engine, concept_id)
    found.pop("items")
    return found
