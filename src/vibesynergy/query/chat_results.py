"""The result of a function in the chat with the AI coach (#382 step 3b): for "make my plan"
the preview card of a concept, and the athlete's two answers to it.

- ``concept_card``: the concept as the athlete reads it in the chat, built from the
  concept's preview and check (``plan_concepts``): per week the phase, kind, hours and the
  sessions per sport, what changes against the present plan, the open findings in plain
  words, what moved into the past and is left out, what changed in the plan since the
  concept was opened, and what the build cost so far. After it was applied: its revision and
  whether that was undone.
- ``apply``: **Doorvoeren**. The athlete applies the concept himself, through the portal's
  own authenticated route (never through the model): one plan revision with its entry,
  notice, undo and room for a comment (``plan_concepts.submit`` as his own act, so
  agreements and his own sessions change with it).
- ``keep``: **Concept**. The concept stays open and listed; the function ends in the chat.

Only concepts opened in the chat (``request_ref`` ``chat:<id>``) are handled here.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import chat as chat_q
from vibesynergy.query import plan_concepts
from vibesynergy.store.schema import chat_message
from vibesynergy.store.schema import plan_revision as revision_table

MAX_FINDINGS = 12


class ResultError(ValueError):
    """The athlete's answer cannot be carried out; plain English, with a ``code``."""

    def __init__(self, message: str, code: str = "invalid") -> None:
        super().__init__(message)
        self.code = code


def _chat_concept(engine: Engine, concept_id: int) -> dict[str, Any]:
    found = plan_concepts.get(engine, concept_id)
    if not str(found.get("request_ref") or "").startswith("chat:"):
        raise LookupError(f"concept {concept_id} was not made in the chat")
    return found


def _sports(sessions: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for s in sessions:
        sport = str(s.get("sport") or "other")
        out[sport] = out.get(sport, 0) + 1
    return out


def build_cost(engine: Engine, concept: dict[str, Any]) -> float | None:
    """What the AI coach's answers that worked on this concept cost, from the athlete's
    request on (the build may span several turns)."""
    ref = str(concept.get("request_ref") or "")
    number = ref.partition(":")[2]
    if not number.isdigit():
        return None
    with engine.connect() as conn:
        start = conn.execute(
            select(chat_message.c.session_id, chat_message.c.seq).where(
                chat_message.c.id == int(number)
            )
        ).first()
        if start is None:
            return None
        rows = conn.execute(
            select(chat_message.c.tools, chat_message.c.cost_usd).where(
                chat_message.c.session_id == start.session_id,
                chat_message.c.seq > start.seq,
                chat_message.c.role == chat_q.ASSISTANT,
            )
        ).all()
    total = 0.0
    for row in rows:
        items = row.tools or []
        if any(
            isinstance(i, dict)
            and (
                i.get("concept") == concept["id"]
                or (i.get("result") or {}).get("concept_id") == concept["id"]
            )
            for i in items
        ):
            total += float(row.cost_usd or 0.0)
    return round(total, 4)


def concept_card(
    engine: Engine, data_dir: Any, concept_id: int, *, today: date, horizon_end: date
) -> dict[str, Any]:
    """The preview card of a concept made in the chat. LookupError when there is none."""
    concept = _chat_concept(engine, concept_id)
    card: dict[str, Any] = {
        "id": concept["id"],
        "status": concept["status"],
        "title": concept["title"],
        "request": concept["request"],
        "start": concept["start"],
        "end": concept["end"],
        "cost_usd": build_cost(engine, concept),
    }
    if concept["status"] == plan_concepts.SUBMITTED:
        result = concept.get("result") or {}
        revision = result.get("revision")
        card["revision"] = revision
        if revision:
            with engine.connect() as conn:
                status = conn.execute(
                    select(revision_table.c.status).where(revision_table.c.id == int(revision))
                ).scalar()
            card["undone"] = status == "reverted"
        return card
    if concept["status"] != plan_concepts.OPEN:
        return card
    preview = plan_concepts.preview(engine, concept_id, today=today, horizon_end=horizon_end)
    changes = {w["monday"]: w for w in preview.get("weeks") or []}
    weeks = []
    for week in preview.get("plan") or []:
        diff = changes.get(week["monday"]) or {}
        sessions = week.get("sessions") or []
        weeks.append(
            {
                "monday": week["monday"],
                "week": week.get("week"),
                "phase": week.get("phase"),
                "kind": week.get("kind"),
                "hours": week.get("hours"),
                "minutes": sum(int(s.get("minutes") or 0) for s in sessions),
                "sports": _sports(sessions),
                "changes": {
                    k: len(diff.get(k) or []) for k in ("added", "changed", "moved", "removed")
                },
            }
        )
    totals = {
        k: sum(w["changes"][k] for w in weeks) for k in ("added", "changed", "moved", "removed")
    }
    sports: dict[str, int] = {}
    for w in weeks:
        for sport, n in w["sports"].items():
            sports[sport] = sports.get(sport, 0) + n
    card.update(
        weeks=weeks,
        sports=sports,
        changes=totals,
        first_plan=bool(preview.get("first_plan")),
        left_out=[
            {k: item.get(k) for k in ("kind", "monday", "date", "sport", "why")}
            for item in preview.get("left_out") or []
        ],
        changed_since_open=[
            {k: item.get(k) for k in ("kind", "monday", "date", "name", "sport", "effect")}
            for item in preview.get("changed_since_open") or []
        ],
    )
    try:
        checked = plan_concepts.check(
            engine, data_dir, concept_id, today=today, horizon_end=horizon_end
        )
        findings = checked.get("findings") or []
        card["findings"] = [
            {"found": f.get("found"), "severity": f.get("severity"), "where": f.get("where")}
            for f in findings[:MAX_FINDINGS]
        ]
        card["more_findings"] = max(0, len(findings) - MAX_FINDINGS)
    except (LookupError, ValueError):
        card["findings"] = None  # the checks did not run: the card says nothing about them
    return card


def apply(
    rt, concept_id: int, *, today: date, horizon_end: date, session_id: int | None = None
) -> dict[str, Any]:
    """Doorvoeren: the athlete applies the concept himself, as one plan revision with its
    entry, notice and undo. Raises ``ResultError`` (``revision_running``, ``not_open``) or
    LookupError."""
    from vibesynergy.coach_runner import replan
    from vibesynergy.query import plan_model

    concept = _chat_concept(rt.engine, concept_id)
    if concept["status"] != plan_concepts.OPEN:
        raise ResultError(f"This concept is {concept['status']} already.", "not_open")
    if replan.running(rt) is not None:
        raise ResultError(
            "A plan revision is running now: apply this when it is done.", "revision_running"
        )
    title = concept["title"] or ""
    out = plan_concepts.submit(
        rt.engine,
        concept_id,
        reason=f"Applied from the chat with the AI coach: {title}".strip(),
        author="portal",
        today=today,
        horizon_end=horizon_end,
        own=True,
        audit={
            "action": "plan.concept.apply",
            "client_id": "portal",
            "detail": {"concept": int(concept_id), "by": "athlete"},
        },
    )
    if out.get("revision"):
        plan_model.mirror_soon(rt.jobs)
    if session_id is not None:
        chat_q.end_function(rt.engine, session_id, concept_id)
    return {
        "revision": out.get("revision"),
        "counts": out.get("counts"),
        "left_out": out.get("left_out"),
        "changed": bool(out.get("revision")),
    }


def keep(engine: Engine, concept_id: int, *, session_id: int | None = None) -> dict[str, Any]:
    """Concept: the concept stays open and listed, nothing changes in the plan; the function
    ends in the chat."""
    concept = _chat_concept(engine, concept_id)
    if concept["status"] != plan_concepts.OPEN:
        raise ResultError(f"This concept is {concept['status']} already.", "not_open")
    if session_id is not None:
        chat_q.end_function(engine, session_id, concept_id)
    return {"id": concept["id"], "status": concept["status"], "title": concept["title"]}


def kept(engine: Engine, limit: int = 5) -> list[dict[str, Any]]:
    """The open concepts made in the chat, newest first: to show again."""
    return [
        {k: c.get(k) for k in ("id", "title", "start", "end", "created_at")}
        for c in plan_concepts.listing(engine, plan_concepts.OPEN, limit=50)
        if str(c.get("request_ref") or "").startswith("chat:")
    ][:limit]
