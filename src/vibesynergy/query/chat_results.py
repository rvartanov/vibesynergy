"""The result of a function in the chat with the AI coach (#382 step 3b): for "make my plan"
the preview card of a concept, and the athlete's two answers to it.

- ``concept_card``: the concept as the athlete reads it in the chat, built from the
  concept's preview and check (``plan_concepts``): per week the phase, kind, hours and the
  sessions per sport, what changes against the present plan, the verdict (``ready``, the
  choices for him, or what needs his look; #465) with the findings behind it in plain
  words, what moved into the past and is left out, what changed in the plan since the
  concept was opened. After it was applied: its revision
  and whether that was undone.
- ``apply``: **Doorvoeren**. The athlete applies the concept himself, through the portal's
  own authenticated route (never through the model): one plan revision with its entry,
  notice, undo and room for a comment (``plan_concepts.submit`` as his own act, so
  agreements and his own sessions change with it). Only the version the card showed
  (``version``), never while the AI coach is still answering; the choices he made in the
  form go into the builder settings, so a later revision starts from them.
- ``keep``: **Concept**. The concept stays open and listed as kept; the function ends.
- ``set_aside``: the concept is discarded; nothing changes in the plan.

Only concepts opened in the chat (``request_ref`` ``chat:<id>``) are handled here, and only
the athlete applies them: their message is marked used when he keeps or applies one, and a
run of the AI coach never submits them (``vibesynergy_plan_concept_submit``).
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import chat as chat_q
from vibesynergy.query import plan_concepts
from vibesynergy.store.schema import audit_log, chat_message
from vibesynergy.store.schema import plan_revision as revision_table

log = logging.getLogger(__name__)

MAX_FINDINGS = 12
# The first finding of a concept the plan would not take as it is (``plan_concepts.check``).
REFUSED = {
    "found": {
        "en": "This concept cannot be carried out as it is: the plan would no longer be complete.",
        "nl": "Dit concept kan zo niet worden doorgevoerd: je schema zou dan niet compleet zijn.",
    },
    "severity": "likely a problem",
    "where": {},
    "status": plan_concepts.OPEN_FINDING,
}
KEEP = "plan.concept.keep"  # the athlete kept a concept made in the chat


class ResultError(ValueError):
    """The athlete's answer cannot be carried out; plain English, with a ``code``."""

    def __init__(self, message: str, code: str = "invalid") -> None:
        super().__init__(message)
        self.code = code


def made_in_chat(concept: dict[str, Any]) -> bool:
    return str(concept.get("request_ref") or "").startswith("chat:")


def _chat_concept(engine: Engine, concept_id: int) -> dict[str, Any]:
    found = plan_concepts.get(engine, concept_id)
    if not made_in_chat(found):
        raise LookupError(f"concept {concept_id} was not made in the chat")
    return found


def version(concept: dict[str, Any]) -> str:
    """The concept's version stamp (``plan_concepts.version``)."""
    return plan_concepts.version(concept)


def concept_version(engine: Engine, concept_id: int) -> str:
    return version(plan_concepts.get(engine, concept_id))


def concept_content(engine: Engine, concept_id: int) -> str:
    """A fingerprint of what the concept holds (its items, range, title and status), without
    when it was written: the same write again leaves it as it was (the loop guard)."""
    import hashlib
    import json

    found = plan_concepts.get(engine, concept_id)
    body = json.dumps(
        [found.get(k) for k in ("items", "start", "end", "title", "status")],
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def _session_of(engine: Engine, concept: dict[str, Any]) -> int | None:
    """The chat session the concept's request message is in."""
    number = str(concept.get("request_ref") or "").partition(":")[2]
    if not number.isdigit():
        return None
    with engine.connect() as conn:
        return conn.execute(
            select(chat_message.c.session_id).where(chat_message.c.id == int(number))
        ).scalar()


def _not_while_answering(engine: Engine, concept: dict[str, Any]) -> int | None:
    """The concept's own session; refused while the AI coach answers there or in another
    session that works on the concept."""
    session_id = _session_of(engine, concept)
    for sid in _sessions(session_id, *chat_q.concept_sessions(engine, concept["id"])):
        if chat_q.running(engine, sid) is not None:
            raise ResultError(
                "The AI coach is still working on this concept: wait for its answer.", "busy"
            )
    return session_id


def _sessions(*ids: int | None) -> list[int]:
    return sorted({i for i in ids if i is not None})


def _end_everywhere(engine: Engine, concept_id: int, *ids: int | None) -> None:
    """The function ends on this concept in ``ids`` and in every session working on it."""
    for sid in _sessions(*ids, *chat_q.concept_sessions(engine, concept_id)):
        chat_q.end_function(engine, sid, concept_id)


def is_kept(engine: Engine, concept_id: int) -> bool:
    with engine.connect() as conn:
        return (
            conn.execute(
                select(audit_log.c.id).where(
                    audit_log.c.action == KEEP,
                    audit_log.c.target == f"plan_concept:{int(concept_id)}",
                )
            ).first()
            is not None
        )


def _sports(sessions: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for s in sessions:
        sport = str(s.get("sport") or "other")
        out[sport] = out.get(sport, 0) + 1
    return out


def coverage(engine: Engine, concept_id: int, *, today: date, horizon_end: date) -> dict:
    """Is the concept whole (#382 step 3c): every week of its range, from start to goal, has
    its week (phase) in the plan as it would be once applied. A week that has already ended
    cannot be written and does not count. ``weeks``: how many it covers, ``written``: how
    many have their week, ``missing``: the Mondays without one."""
    from datetime import timedelta

    concept = plan_concepts.get(engine, concept_id)
    if concept["status"] != plan_concepts.OPEN:
        return {"weeks": 0, "written": 0, "missing": []}
    first = date.fromisoformat(concept["start"])
    first -= timedelta(days=first.weekday())
    last = date.fromisoformat(concept["end"])
    preview = plan_concepts.preview(engine, concept_id, today=today, horizon_end=horizon_end)
    written = {w["monday"] for w in preview.get("plan") or [] if w.get("phase")}
    mondays = []
    day = first
    while day <= last:
        if day + timedelta(days=6) >= today:  # not ended yet: it can still be written
            mondays.append(day.isoformat())
        day += timedelta(days=7)
    missing = [m for m in mondays if m not in written]
    return {"weeks": len(mondays), "written": len(mondays) - len(missing), "missing": missing}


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
        "version": plan_concepts.shown_stamp(engine, concept),
        "kept": is_kept(engine, concept["id"]),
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
        if checked.get("refused"):
            findings = [REFUSED, *findings]
        card["findings"] = [
            {
                k: f.get(k)
                for k in ("found", "severity", "where", "status", "reason")
                if f.get(k) is not None
            }
            for f in findings[:MAX_FINDINGS]
        ]
        card["more_findings"] = max(0, len(findings) - MAX_FINDINGS)
        # What the card leads with (#465): the verdict, never the list of findings.
        card["verdict"] = plan_concepts.verdict(findings, shown=True)
    except (LookupError, ValueError):
        card["findings"] = None  # the checks did not run: the card says nothing about them
        card["verdict"] = {"state": plan_concepts.NEEDS_LOOK, "choices": 0, "unchecked": True}
    return card


def apply(
    rt,
    concept_id: int,
    *,
    today: date,
    horizon_end: date,
    session_id: int | None = None,
    shown: str | None = None,
) -> dict[str, Any]:
    """Doorvoeren: the athlete applies the concept himself, as one plan revision with its
    entry, notice and undo. ``shown``: the version his card showed; another one is refused
    (``changed``), as is a concept the AI coach is still answering on (``busy``). Raises
    ``ResultError`` (also ``revision_running``, ``not_open``) or LookupError."""
    from vibesynergy.coach_runner import replan
    from vibesynergy.query import plan_changes, plan_model

    concept = _chat_concept(rt.engine, concept_id)
    if concept["status"] != plan_concepts.OPEN:
        raise ResultError(f"This concept is {concept['status']} already.", "not_open")
    own_session = _not_while_answering(rt.engine, concept)
    if session_id is not None and chat_q.running(rt.engine, session_id) is not None:
        raise ResultError(
            "The AI coach is still working on this concept: wait for its answer.", "busy"
        )
    if not shown or shown != plan_concepts.shown_stamp(rt.engine, concept):
        raise ResultError(
            "This concept changed after its preview was shown: look at it again.", "changed"
        )
    if replan.running(rt) is not None:
        raise ResultError(
            "A plan revision is running now: apply this when it is done.", "revision_running"
        )
    title = concept["title"] or ""
    try:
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
            # Compared again inside the revision's transaction: a write that lands after the
            # checks above changes nothing.
            expected=shown,
            language=plan_changes.plan_language(rt.settings.data_dir),
            data_dir=rt.settings.data_dir,
        )
    except (plan_concepts.ConceptChanged, plan_model.PlanMoved) as exc:
        raise ResultError(
            "This concept changed after its preview was shown: look at it again.", "changed"
        ) from exc
    plan_concepts.use_request(
        rt.engine, concept.get("request_ref"), author="portal", concept_id=concept_id
    )
    if out.get("revision"):
        plan_model.mirror_soon(rt.jobs)
    saved = save_choices(rt, concept, today=today, revision=out.get("revision"))
    _end_everywhere(rt.engine, concept_id, session_id, own_session)
    return {
        "revision": out.get("revision"),
        "counts": out.get("counts"),
        "left_out": out.get("left_out"),
        "changed": bool(out.get("revision")),
        "settings": saved,
    }


# --- the form's choices into the builder settings ---------------------------------------------


def form_answers(engine: Engine, concept: dict[str, Any]) -> dict[str, Any]:
    """What the athlete answered in the form for this concept: his request message's form
    and the answers he sent after it in the same session (later ones win)."""
    number = str(concept.get("request_ref") or "").partition(":")[2]
    if not number.isdigit():
        return {}
    with engine.connect() as conn:
        start = conn.execute(
            select(chat_message.c.session_id, chat_message.c.seq).where(
                chat_message.c.id == int(number)
            )
        ).first()
        if start is None:
            return {}
        rows = conn.execute(
            select(chat_message.c.form)
            .where(
                chat_message.c.session_id == start.session_id,
                chat_message.c.seq >= start.seq,
                chat_message.c.role == chat_q.USER,
            )
            .order_by(chat_message.c.seq)
        ).all()
    out: dict[str, Any] = {}
    for row in rows:
        form = row.form if isinstance(row.form, dict) else {}
        if form.get("function") == "plan" and isinstance(form.get("answers"), dict):
            out.update({k: v for k, v in form["answers"].items() if v not in (None, "", [])})
    return out


HOURS_RANGES = {
    "4": (2.0, 4.0),
    "6": (4.0, 6.0),
    "8": (6.0, 8.0),
    "10": (8.0, 10.0),
    "12": (10.0, 12.0),
    "13": (12.0, 15.0),
}


# The extras of the form and the builder setting each one is (#417): each read and written
# as itself.
EXTRA_KEYS = ("strength", "mobility", "core")


def settings_change(
    answers: dict[str, Any],
    stored: dict[str, Any],
    races: dict[str, dict[str, Any]] | None = None,
    *,
    engine: Engine | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """The builder settings the answers stand for; only what he answered. ``races``: his
    races by id; with a goal race the plan's sport, type and distance follow from it
    (``plan_builder.race_settings``), so a saved goal is never refused against an older
    stored sport (#417). Applying the form unchanged leaves his settings as they were."""
    from vibesynergy.coach_runner import functions
    from vibesynergy.query import plan_blocks, plan_builder, plan_preferences

    change: dict[str, Any] = {}
    goal = answers.get("goal")
    if plan_blocks.answered(goal):  # a block without a race: the server says when it ends
        details = answers.get("details")
        given = (details.get("settings") or {}) if isinstance(details, dict) else {}
        again = (given.get("starting_point") or {}).get("again")
        change.update(plan_blocks.chosen(engine, goal, stored, today, again) or {})
    elif goal == "none":
        change["goal"] = {"none": True}
    elif goal:
        change["goal"] = {"race": str(goal)}
        race = (races or {}).get(str(goal))
        if race is not None:
            follows = plan_builder.race_settings(race)
            another = (stored.get("goal") or {}).get("race") != str(goal)
            # Another race's own kilometres always go along: the stored ones were the old race's.
            change.update(
                {
                    k: v
                    for k, v in follows.items()
                    if stored.get(k) != v or (another and k == "custom")
                }
            )
            sport = follows.get("sport")
            own = stored.get("distance")
            # The race has no usable distance and his distance is of another sport: a
            # distance of its own, which every method of the sport takes.
            if (
                sport
                and own
                and "distance" not in follows
                and own not in plan_builder.SPORTS[sport]["distances"]
            ):
                change["distance"] = "custom"
                km = plan_builder.race_km(race)
                change.update(plan_builder.race_custom(sport, km))
    sports = answers.get("sports")
    if isinstance(sports, list) and sports:
        endurance = [s for s in sports if s in functions.ENDURANCE]
        if set(endurance) == set(functions.ENDURANCE):
            change["sport"] = "triathlon"
        elif len(endurance) == 1 and endurance[0] in plan_builder.SPORTS:
            change["sport"] = endurance[0]
    extras = answers.get("extras")
    if extras is None and isinstance(sports, list) and sports:
        # Answers from before #417 had strength and mobility among the sports.
        extras = [s for s in sports if s in EXTRA_KEYS] or None
    if isinstance(extras, list) and extras:
        none = functions.NO_EXTRAS in extras
        for key in EXTRA_KEYS:
            on = key in extras
            # Only what he has set, or turns on, or turns off with "nothing extra": a key
            # left alone keeps its stored (or default) value.
            if key not in stored and not on and not none:
                continue
            if key == "strength":
                change[key] = on
            else:
                found = stored.get(key)
                table: dict[str, Any] = dict(found) if isinstance(found, dict) else {}
                change[key] = {**table, "on": on}
    days = answers.get("days")
    if isinstance(days, list) and len(days) >= plan_builder.MIN_TRAINING_DAYS:
        change["training_days"] = sorted(int(d) for d in days)
    hours = HOURS_RANGES.get(str(answers.get("hours") or ""))
    if hours:
        change["hours_min"], change["hours_max"] = hours
    method = answers.get("method")
    if method and method != functions.COACH_CHOOSES:
        change["method"] = str(method)
    # The plan settings sent with the form (#433), as he left them: saved with the rest.
    details = answers.get("details")
    if isinstance(details, dict) and set(details) & {"settings", *functions.WIZARD_DETAILS}:
        keys = functions.detail_keys()
        given = {k: v for k, v in (details.get("settings") or {}).items() if k in keys}
        # A kind of race is for a ride only; the race can be another one by now.
        if not functions.is_ride_kind((races or {}).get(str(goal)), given.get("distance")):
            given.pop("distance", None)
        change.update(given)
        if "distance" in given:
            # The kind of race the athlete chose goes before the kilometres of the race.
            change.pop("custom", None)
            change.update({"custom": None} if "custom" in stored else {})
        # Only what he changed: his other days stay as they are now (#1189).
        if isinstance(details.get("long_days"), dict):
            days_now = plan_preferences.active(stored.get("preferences") or {})
            wished = {f"long_{s}_days": d for s, d in details["long_days"].items()}
            change["preferences"] = {**days_now, **wished}
        change.update({k: None for k in details.get("cleared") or () if k in stored})
        most, least = change.get("hours_max"), change.get("hours_min", stored.get("hours_min"))
        if most is not None and (least is None or float(least) > float(most)):
            change["hours_min"] = max(1.0, float(most) - 2)  # the most he has goes first
    return change


def own_races(engine: Engine, today: date) -> dict[str, dict[str, Any]]:
    """His races from today, by id, as ``settings_change`` reads them."""
    from vibesynergy.query import races

    return {r["source_id"]: r for r in races.rows(engine, today, since=today)}


def save_choices(
    rt, concept: dict[str, Any], *, today: date, revision: int | None = None
) -> list[str]:
    """Write the choices he made for this concept into the builder settings (no revision
    follows: the concept just applied, as ``revision``, is the plan). Returns the keys saved."""
    from vibesynergy.query import plan_builder, template_season

    answers = form_answers(rt.engine, concept)
    data_dir = rt.settings.data_dir
    before = plan_builder.chosen_settings(data_dir)
    change = settings_change(
        answers, before, own_races(rt.engine, today), engine=rt.engine, today=today
    )
    saved = save_change(rt, change, today=today, coach_chooses=_coach_chooses(answers))
    if template_season.START in saved:  # from the plan form with the wizard: a plan of its own
        template_season.use_up(data_dir)
        if revision:
            template_season.made_by_coach(rt.engine, data_dir, today, revision, before)
    return saved + save_priorities(rt, answers)


def save_priorities(rt, answers: dict[str, Any]) -> list[str]:
    """The race priorities he set in the form (#433), each through ``race_events`` as the
    builder saves them. A race that is gone or refuses is left out. Returns ``race:<id>``
    for each saved."""
    from vibesynergy.query import race_events

    details = answers.get("details")
    races = details.get("races") if isinstance(details, dict) else None
    saved = []
    for ident, priority in (races or {}).items():
        try:
            race_events.change(
                rt.engine, ident, {"priority": priority}, reason="plan form", author="portal"
            )
            saved.append(f"race:{ident}")
        except race_events.RaceError as exc:
            log.info("chat: race priority from the form not saved: %s", exc)
    return saved


def _coach_chooses(answers: dict[str, Any]) -> bool:
    from vibesynergy.coach_runner import functions

    return answers.get("method") in (None, functions.COACH_CHOOSES)


def save_change(
    rt, change: dict[str, Any], *, today: date, coach_chooses: bool = False
) -> list[str]:
    """Save a settings change from the form. The form greys what the builder would refuse
    (#417), so what it accepted is saved whole; when he let the AI coach choose the method,
    a method stored before that no longer fits his new race or sports does not hold his
    choices back (the builder names it). A choice the builder still refuses next to what is
    stored is left out, one by one. Returns the keys saved."""
    from vibesynergy.query import plan_builder, plan_changes

    data_dir = rt.settings.data_dir
    if not change:
        return []
    try:
        plan_changes.save_settings(data_dir, change, engine=rt.engine, today=today)
        return sorted(change)
    except ValueError:
        pass
    if coach_chooses:
        checked = plan_builder.validate(change, removals=True)
        chosen = {
            **plan_builder.defaults(rt.engine, today),
            **plan_builder.chosen_settings(data_dir),
            **{k: v for k, v in checked.items() if v is not None},
        }
        found = plan_builder.choice_problems(
            rt.engine, chosen, plan_builder.goal_races(rt.engine, today)
        )
        if all(p["kind"] in ("method", "no_race") for p in found):
            plan_changes.save_settings(data_dir, change)  # validated, the method left open
            return sorted(change)
    saved = []
    for key, value in change.items():  # one by one: keep what fits
        try:
            plan_changes.save_settings(data_dir, {key: value}, engine=rt.engine, today=today)
            saved.append(key)
        except ValueError as exc:
            log.info("chat: builder setting %s from the form not saved: %s", key, exc)
    return sorted(saved)


def keep(engine: Engine, concept_id: int, *, session_id: int | None = None) -> dict[str, Any]:
    """Concept: the concept stays open and listed as kept, nothing changes in the plan; the
    function ends in the chat. Its request message is used: no run applies it later."""
    concept = _chat_concept(engine, concept_id)
    if concept["status"] != plan_concepts.OPEN:
        raise ResultError(f"This concept is {concept['status']} already.", "not_open")
    own_session = _not_while_answering(engine, concept)
    if not is_kept(engine, concept_id):
        with engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(),
                    actor="portal",
                    action=KEEP,
                    author="portal",
                    target=f"plan_concept:{int(concept_id)}",
                    detail={"concept": int(concept_id), "by": "athlete"},
                )
            )
    plan_concepts.use_request(
        engine, concept.get("request_ref"), author="portal", concept_id=concept_id
    )
    _end_everywhere(engine, concept_id, session_id, own_session)
    return {"id": concept["id"], "status": concept["status"], "title": concept["title"]}


def set_aside(engine: Engine, concept_id: int, *, session_id: int | None = None) -> dict[str, Any]:
    """Discard: the concept is closed, nothing changes in the plan."""
    concept = _chat_concept(engine, concept_id)
    if concept["status"] != plan_concepts.OPEN:
        raise ResultError(f"This concept is {concept['status']} already.", "not_open")
    own_session = _not_while_answering(engine, concept)
    plan_concepts.discard(engine, concept_id, author="portal", own=True)
    plan_concepts.use_request(
        engine, concept.get("request_ref"), author="portal", concept_id=concept_id
    )
    _end_everywhere(engine, concept_id, session_id, own_session)
    return {"id": concept["id"], "status": plan_concepts.DISCARDED}


def kept(engine: Engine, limit: int = 5) -> list[dict[str, Any]]:
    """The open concepts made in the chat, newest first: the ones he kept (``kept``, to show
    again) and the ones left unfinished (a stop, an error or a ceiling; only to discard).
    The ones an active function works on, in any session, are not listed."""
    active = chat_q.active_concepts(engine)
    out = []
    for c in plan_concepts.listing(engine, plan_concepts.OPEN, limit=50):
        if not made_in_chat(c) or c["id"] in active:
            continue
        out.append(
            {
                **{k: c.get(k) for k in ("id", "title", "start", "end", "created_at")},
                "kept": is_kept(engine, c["id"]),
            }
        )
    return out[:limit]
