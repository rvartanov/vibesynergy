"""Concept plans (#382, step 2): a staged plan an AI session writes, checks and submits.

A concept covers a date range of the plan. It keeps the athlete's request and choices, and
the weeks, targets and sessions it would change, in the shape a plan revision takes
(``plan_revision.apply``). It is a workspace: it never touches the stored plan, the calendar
mirror or a device until it is submitted.

- ``open_concept``: a concept for a range, starting from the stored plan (``stored``: only
  what is written changes) or empty (``empty``: every stored session of the range that the
  concept does not keep is taken out on submit; agreements and the athlete's own sessions
  stay).
- ``write``: weeks, targets and sessions into the concept; each write is checked as a plan
  write is (steps understood, complete on its own, not in the past), never coached.
- ``preview``: the concept against the stored plan, as the revision it would be (per week
  before and after, every change, the flags its entry would carry) and the plan of the
  range as it would be.
- ``check``: the plan checks (``plan_checks``) on the plan as it would be once applied:
  findings that inform, never a refusal.
- ``submit``: one plan revision through ``plan_revision.apply`` (log entry, notice, undo
  and comments as every revision). Agreements and the athlete's own sessions keep the
  existing ownership rule: unless the athlete himself submits, their changes are left out
  of the revision and returned as plan tool calls for the tool to store as proposals.
- ``discard``: the concept is set aside; it stays listed as discarded.

Nothing here decides what the plan should be: the AI session does, with the athlete.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, insert, select, update

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import plan_model, plan_revision
from vibesynergy.store.schema import plan_concept, plan_session, plan_week

OPEN, SUBMITTED, DISCARDED = "open", "submitted", "discarded"
STATUSES = (OPEN, SUBMITTED, DISCARDED)
STORED, EMPTY = "stored", "empty"
MAX_OPEN = 20
MAX_DAYS = 400  # a season and a bit
TITLE_LIMIT = 200
REQUEST_LIMIT = 4000
CHOICES_LIMIT = 8000


class ConceptError(ValueError):
    """A concept call that cannot be done, with a message that says why."""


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
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Sessions, weeks and targets as ``vibesynergy_revision_tune`` takes them, checked and
    turned into ``plan_revision.apply``'s input. A session with ``template_id`` is built
    from the workout method in the knowledge base. Raises ValueError with what is wrong."""
    from vibesynergy.query import self_contained, workout_library, workout_method, workout_rerender

    method = None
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
        sport = raw.get("sport")
        description = str(raw.get("description") or "")
        template = None
        if raw.get("template_id"):
            if description.strip():
                raise ValueError("pass description or template_id, not both")
            method = method or workout_method.load(engine)
            try:
                built = workout_library.render(
                    str(raw["template_id"]), "nl", method, **(raw.get("template_params") or {})
                )
            except TypeError as exc:
                raise ValueError(str(exc)) from exc
            description = built["text"]
            name = name or built["name"]
            sport = sport or built["type"]
            template = workout_rerender.stamp(built, method, "nl")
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


def open_concept(
    engine: Engine,
    *,
    start: Any,
    end: Any,
    author: str,
    today: date,
    title: str = "",
    request: str | None = None,
    requested_by_athlete: bool = False,
    choices: dict[str, Any] | None = None,
    base: str = STORED,
) -> dict[str, Any]:
    """A new concept for ``start``..``end`` (days after today). ``request``: what was asked,
    in the athlete's words when ``requested_by_athlete`` (or ``comment:<id>`` of his
    comment); ``choices``: the preset choices of the request, as given."""
    import json

    from vibesynergy.query import plan_changes

    first, last = _day(start, "start"), _day(end, "end")
    if last < first:
        raise ConceptError("end comes before start")
    if last <= today:
        raise ConceptError("a concept is about days after today")
    if (last - first).days > MAX_DAYS:
        raise ConceptError(f"a concept covers at most {MAX_DAYS} days")
    if base not in (STORED, EMPTY):
        raise ConceptError(f"start_from is {STORED} or {EMPTY}")
    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        raise ConceptError("there is no plan yet: create one with `vibesynergy plan create`")
    if choices is not None and not isinstance(choices, dict):
        raise ConceptError("choices is an object")
    if choices is not None and len(json.dumps(choices, default=str)) > CHOICES_LIMIT:
        raise ConceptError(f"choices are at most {CHOICES_LIMIT} characters as JSON")
    if requested_by_athlete:
        try:
            words = plan_changes.request_text(engine, True, request)
        except plan_changes.ChangeError as exc:
            raise ConceptError(str(exc).replace("request_ref", "request")) from None
    else:
        words = " ".join(str(request or "").split())[:REQUEST_LIMIT] or None
    label = " ".join(str(title or "").split())[:TITLE_LIMIT] or (
        f"Concept {first.isoformat()} to {last.isoformat()}"
    )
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
                requested_by_athlete=bool(requested_by_athlete),
                choices=choices,
                items=_empty_items(),
                author=author,
                created_at=now,
                updated_at=now,
            )
            .returning(plan_concept.c.id)
        ).scalar_one()
    return get(engine, int(ident))


def _open(engine: Engine, concept_id: int) -> dict[str, Any]:
    found = get(engine, concept_id)
    if found["status"] != OPEN:
        raise ConceptError(f"concept {concept_id} is {found['status']}: it is not changed")
    if found["plan_id"] != plan_model.current_plan_id(engine):
        raise ConceptError(f"concept {concept_id} belongs to a plan that is no longer current")
    return found


def _stored_ids(engine: Engine, plan_id: str, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    with engine.connect() as conn:
        return {
            r[0]
            for r in conn.execute(
                select(plan_session.c.id).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id.in_(ids)
                )
            )
        }


def write(
    engine: Engine,
    concept_id: int,
    *,
    today: date,
    horizon_end: date,
    sessions: list[dict[str, Any]] | None = None,
    weeks: list[dict[str, Any]] | None = None,
    targets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Weeks, targets and sessions into a concept (the shapes of ``parse_items``). A week's
    fields add to what the concept has for that week; a target or session replaces the
    concept's one with the same week and sport or id. A new session gets its id here, so a
    later write can change or take it out. Every item lies in the concept's range. The
    whole concept is checked as the revision would check it before it is kept."""
    found = _open(engine, concept_id)
    first, last = date.fromisoformat(found["start"]), date.fromisoformat(found["end"])
    plan_id = found["plan_id"]
    new_sessions, new_weeks, new_targets = parse_items(
        engine, sessions=sessions, weeks=weeks, targets=targets
    )
    items = found["items"]

    def inside(day: date, what: str) -> None:
        if not first - timedelta(days=first.weekday()) <= day <= last:
            raise ConceptError(
                f"{what} {day.isoformat()} is outside the concept "
                f"({found['start']} to {found['end']})"
            )

    week_list = [dict(w) for w in items.get("weeks") or []]
    by_monday = {w["monday"]: w for w in week_list}
    for item in new_weeks:
        monday = _monday(item["monday"])
        inside(monday, "the week of")
        stored = by_monday.get(monday.isoformat())
        if stored is None:
            stored = {"monday": monday.isoformat()}
            by_monday[monday.isoformat()] = stored
            week_list.append(stored)
        stored.update({k: v for k, v in item.items() if k != "monday"})
    target_list = [dict(t) for t in items.get("targets") or []]
    for item in new_targets:
        monday = _monday(item["monday"])
        inside(monday, "the week of")
        key = (monday.isoformat(), str(item["sport"]).strip().lower())
        target_list = [t for t in target_list if (t["monday"], t["sport"]) != key]
        target_list.append(_stored_item({**item, "monday": monday, "sport": key[1]}))
    session_list = [dict(s) for s in items.get("sessions") or []]
    stored_ids = _stored_ids(engine, plan_id, [str(i["id"]) for i in new_sessions if i.get("id")])
    for item in new_sessions:
        if item.get("remove"):
            ident = item["id"]
            mine = any(s["id"] == ident and not s.get("remove") for s in session_list)
            session_list = [s for s in session_list if s["id"] != ident]
            if ident in stored_ids:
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
    # The whole concept as the revision would be: a past day, an ended week or a session of
    # another plan is said now, not at submit.
    diff = _diff({**found, "items": updated}, engine, today=today, horizon_end=horizon_end)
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
    }


# --- the concept as a revision ------------------------------------------------------------------


def _implicit_removals(
    engine: Engine, concept: dict[str, Any], today: date, mentioned: set[str]
) -> list[dict[str, Any]]:
    """For a concept that starts empty: the stored planned sessions of its range (after
    today) it does not mention, to take out. Agreements and the athlete's own sessions stay
    (the same rule as the plan builder's merge)."""
    if concept["base"] != EMPTY:
        return []
    first = max(date.fromisoformat(concept["start"]), today + timedelta(days=1))
    last = date.fromisoformat(concept["end"])
    with engine.connect() as conn:
        rows = [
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
    agreed, methods = _ownership(engine, concept["plan_id"])
    return [
        {"id": r["id"], "remove": True}
        for r in rows
        if r["id"] not in mentioned and _protected_session(engine, r, agreed, methods) is None
    ]


def _inputs(
    engine: Engine, concept: dict[str, Any], today: date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """The concept's items as ``plan_revision.apply`` takes them."""
    items = concept["items"]
    weeks = [{**w, "monday": date.fromisoformat(w["monday"])} for w in items.get("weeks") or []]
    targets = [{**t, "monday": date.fromisoformat(t["monday"])} for t in items.get("targets") or []]
    sessions = [
        s if s.get("remove") else {**s, "date": date.fromisoformat(s["date"])}
        for s in items.get("sessions") or []
    ]
    sessions += _implicit_removals(engine, concept, today, {s["id"] for s in sessions})
    return weeks, targets, sessions


def _diff(
    concept: dict[str, Any], engine: Engine, *, today: date, horizon_end: date
) -> dict[str, Any]:
    weeks, targets, sessions = _inputs(engine, concept, today)
    return plan_revision.apply(
        engine,
        reason=concept["title"],
        author=concept["author"],
        cause=_cause(concept),
        today=today,
        horizon_end=horizon_end,
        weeks=weeks,
        targets=targets,
        sessions=sessions,
        plan_id=concept["plan_id"],
        dry_run=True,
    )


def _cause(concept: dict[str, Any]) -> dict[str, Any]:
    cause: dict[str, Any] = {"kind": "build", "concept": concept["id"]}
    if concept.get("request"):
        cause["text"] = concept["request"][:300]
        cause["requested_by_athlete"] = bool(concept.get("requested_by_athlete"))
    return cause


def _ownership(engine: Engine, plan_id: str) -> tuple[set[int], list[Any]]:
    from vibesynergy.query import plan_builder, workout_method

    return plan_builder.agreements(engine, plan_id), workout_method.versions(engine)


def _protected_session(
    engine: Engine, row: dict[str, Any], agreed: set[int], methods: list[Any]
) -> str | None:
    """Why a stored session changes only through a proposal, or None: it carries an
    agreement, or it is the athlete's own (not from a template)."""
    from vibesynergy.query import plan_builder

    if row["version"] in agreed:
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
    agreed, methods = _ownership(engine, plan_id)
    with engine.connect() as conn:
        week_versions = {
            r["n"]: r["version"]
            for r in conn.execute(
                select(plan_week.c.n, plan_week.c.version).where(plan_week.c.plan_id == plan_id)
            ).mappings()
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
        if week_versions.get(item["week"]) in agreed:
            out.append({"kind": "weeks", "week": item["week"], "why": "agreement"})
    for item in changes.get("targets") or []:
        if week_versions.get(item["week"]) in agreed:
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
        why = _protected_session(engine, row, agreed, methods) if row else None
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
    sessions (``ownership``), and the plan of the range as it would be (``plan``).
    ``full``: every change with its state before and after too. Nothing is written."""
    found = get(engine, concept_id)
    out: dict[str, Any] = {"concept": {k: v for k, v in found.items() if k != "items"}}
    out["concept"]["items"] = found["items"]
    if found["status"] != OPEN:
        return out
    diff = _diff(found, engine, today=today, horizon_end=horizon_end)
    out.update(
        counts=diff["counts"],
        weeks=diff["weeks"],
        flags=diff["flags"],
        ownership=ownership(engine, found["plan_id"], diff["changes"]),
        plan=_range_plan(engine, found, diff["changes"]),
    )
    if full:
        out["changes"] = diff["changes"]
    return out


def check(
    engine: Engine, data_dir: Any, concept_id: int, *, today: date, horizon_end: date
) -> dict[str, Any]:
    """The plan checks on the plan as it would be once the concept is applied, in the
    concept's weeks (and season-wide): findings to weigh, never a refusal."""
    from vibesynergy.query import plan_checks

    found = _open(engine, concept_id)
    diff = _diff(found, engine, today=today, horizon_end=horizon_end)
    out = plan_checks.concept(
        engine,
        data_dir,
        diff["changes"],
        start=date.fromisoformat(found["start"]),
        end=date.fromisoformat(found["end"]),
    )
    return {"concept_id": int(concept_id), "counts_changed": diff["counts"], **out}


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
                    "description": plan_model.session_text(after),
                    "sport": after.get("sport"),
                    "slot": after.get("slot"),
                    "template": template,
                },
            )
        )
    return out


def submit(
    engine: Engine,
    concept_id: int,
    *,
    reason: str,
    author: str,
    today: date,
    horizon_end: date,
    own: bool,
) -> dict[str, Any]:
    """Apply the concept as one plan revision (``plan_revision.apply``: one plan version,
    the feed entry and notice, undo and comments). ``own``: the athlete himself submits, so
    agreements and his own sessions change with it; else their changes are left out of the
    revision and returned under ``held`` as plan tool calls (``proposal_calls``) for the
    caller to store as proposals. The concept is marked submitted with its revision."""
    if not (reason or "").strip():
        raise ConceptError("a reason is required: why, in a sentence or two for the athlete")
    found = _open(engine, concept_id)
    diff = _diff(found, engine, today=today, horizon_end=horizon_end)
    held_keys = (
        set() if own else {_key(e) for e in ownership(engine, found["plan_id"], diff["changes"])}
    )
    held: dict[str, list[dict[str, Any]]] = {"weeks": [], "targets": [], "sessions": []}
    for kind in ("weeks", "targets", "sessions"):
        for item in diff["changes"][kind]:
            if _item_key(kind, item) in held_keys:
                held[kind].append(item)
    held_ids = {i["id"] for i in held["sessions"]}
    held_weeks = {i["monday"] for i in held["weeks"]}
    held_targets = {(i["monday"], i["sport"]) for i in held["targets"]}
    weeks, targets, sessions = _inputs(engine, found, today)
    weeks = [w for w in weeks if _monday(w["monday"]).isoformat() not in held_weeks]
    targets = [
        t
        for t in targets
        if (_monday(t["monday"]).isoformat(), str(t["sport"]).strip().lower()) not in held_targets
    ]
    sessions = [s for s in sessions if s["id"] not in held_ids]
    applied = plan_revision.apply(
        engine,
        reason=reason,
        author=author,
        cause=_cause(found),
        today=today,
        horizon_end=horizon_end,
        weeks=weeks,
        targets=targets,
        sessions=sessions,
        plan_id=found["plan_id"],
    )
    result = {
        "revision": applied["revision"],
        "version": applied["version"],
        "counts": applied["counts"],
        "held": {k: len(v) for k, v in held.items()},
    }
    with engine.begin() as conn:
        conn.execute(
            update(plan_concept)
            .where(plan_concept.c.id == int(concept_id))
            .values(
                status=SUBMITTED,
                submitted_at=utc_now(),
                updated_at=utc_now(),
                revision_id=applied["revision"],
                result=result,
            )
        )
    return {
        **result,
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


def discard(engine: Engine, concept_id: int) -> dict[str, Any]:
    """Set an open concept aside: it stays listed as discarded and changes nothing."""
    _open_any_plan(engine, concept_id)
    with engine.begin() as conn:
        conn.execute(
            update(plan_concept)
            .where(plan_concept.c.id == int(concept_id))
            .values(status=DISCARDED, updated_at=utc_now())
        )
    found = get(engine, concept_id)
    found.pop("items")
    return found


def _open_any_plan(engine: Engine, concept_id: int) -> None:
    found = get(engine, concept_id)
    if found["status"] != OPEN:
        raise ConceptError(f"concept {concept_id} is {found['status']}: it is not changed")
