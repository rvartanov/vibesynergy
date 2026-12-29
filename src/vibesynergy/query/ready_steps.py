"""The week-by-week choice of a ready-made plan with ``steps`` (walking and running): after a
week's last session the athlete goes on, does the week again or goes a week back
(docs/plan-methods/ready-made-plans.md, WALKRUN-3).

Where the plan stands comes from its newest revision that is not undone: the Monday it began
on, with which of the plan's weeks. Doing a week again or going back is one new revision from
the next week on, so its undo brings the weeks back; going on changes nothing and is only
remembered (``ready_week_done`` in the portal preferences).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.core.timeutil import Window
from vibesynergy.query import plan as plan_q
from vibesynergy.query import plan_model, plan_revision, ready_plans
from vibesynergy.store.schema import plan_revision as revisions
from vibesynergy.store.schema import plan_session

ON, AGAIN, BACK = "on", "again", "back"


def _standing(engine: Engine, plan_id: str) -> dict[str, Any] | None:
    """The cause of the newest standing revision that put a ready-made plan in the calendar,
    when that plan has steps."""
    with engine.connect() as conn:
        causes = conn.execute(
            select(revisions.c.cause)
            .where(revisions.c.plan_id == plan_id, revisions.c.status == plan_revision.APPLIED)
            .order_by(revisions.c.id.desc())
        ).scalars()
        cause = next((c for c in causes if (c or {}).get("kind") == "ready_plan"), None)
    plan = ready_plans.load().get((cause or {}).get("plan", ""))
    return cause if plan and plan.get("steps") and cause and cause.get("monday") else None


def _days(engine: Engine, plan_id: str, origin: str, monday: date) -> list[date]:
    """The days of the plan's sessions in a week, skipped ones too, and of the runs the
    athlete planned or changed by hand (an edited session no longer carries the plan's name)."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                plan_session.c.date,
                plan_session.c.workout,
                plan_session.c.sport,
                plan_session.c.status,
            ).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.date.between(monday, monday + timedelta(days=6)),
            )
        )
        return sorted(
            r.date
            for r in rows
            if str((r.workout or {}).get("origin", "")).startswith(origin)
            or (r.status == "planned" and plan_q.family(r.sport) == "run")
        )


def _still_to_do(engine: Engine, today: date) -> bool:
    reply = plan_q.plan(
        engine, Window(today, today), today, include_calendar=False, include_sync_status=False
    )
    return any(
        i["kind"] in plan_q.TRAINING_KINDS and i.get("status") == "today" and not i.get("done_by")
        for i in reply["items"]
    )


def _ahead(engine: Engine, plan_id: str, origin: str, since: date) -> bool:
    """Whether the plan still has sessions in the calendar from a day on."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.workout).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == "planned",
                plan_session.c.date >= since,
            )
        ).scalars()
        return any(str((w or {}).get("origin", "")).startswith(origin) for w in rows)


def question(engine: Engine, today: date, answered: str | None = None) -> dict[str, Any] | None:
    """The week to choose about, from its last session until the next week's first one: which
    week of how many it was, and the choices that are open. None when there is none, or when
    the athlete already chose to go on after it (``answered``: that week's Monday)."""
    plan_id = plan_model.current_plan_id(engine)
    cause = _standing(engine, plan_id) if plan_id else None
    if plan_id is None or cause is None:
        return None
    plan = ready_plans.load()[cause["plan"]]
    origin = f"{ready_plans.ORIGIN}{plan['id']}@"
    monday = today - timedelta(days=today.weekday())
    now = _days(engine, plan_id, origin, monday)
    if now and now[0] <= today:
        if now[-1] > today or (now[-1] == today and _still_to_do(engine, today)):
            return None
    else:  # before this week's first session: last week is still open to choose about
        monday -= timedelta(weeks=1)
        if not _days(engine, plan_id, origin, monday):
            return None
        # The week again starts on its first weekday; from that day on it is under way.
        usual = ready_plans.apart(tuple(cause["days"]), len(plan["week"][0]["sessions"]))
        if today.weekday() >= usual[0]:
            return None
    # A week before the newest revision was chosen about already: that choice made it.
    begun = date.fromisoformat(cause["monday"])
    n = cause["week"] + (monday - begun).days // 7
    if monday < begun or n > plan["weeks"] or answered == monday.isoformat():
        return None
    last = n == plan["weeks"]
    if not _ahead(engine, plan_id, origin, monday if last else today):
        return None  # another plan took its place
    return {
        "monday": monday.isoformat(),
        "week": n,
        "weeks": plan["weeks"],
        "last": last,
        "choices": [ON, AGAIN, *([BACK] if n > 1 else [])],
    }


def choose(
    engine: Engine,
    data_dir: Any,
    today: date,
    *,
    monday: str,
    choice: str,
    author: str,
    reason: str,
    lang: str = "nl",
    answered: str | None = None,
) -> dict[str, Any]:
    """Carry out the choice after the week of ``monday``. ``on`` writes nothing in the plan."""
    asked = question(engine, today, answered)
    if asked is None or asked["monday"] != monday:
        raise ValueError("this week is no longer open to choose about")
    if choice not in asked["choices"]:
        raise ValueError(f"choice: one of {', '.join(asked['choices'])}")
    if choice == ON:
        return {"choice": ON, "monday": monday, "revision": None}
    plan_id = plan_model.current_plan_id(engine)
    cause = _standing(engine, plan_id) if plan_id else None
    assert cause is not None  # there was a question
    week = asked["week"] - (choice == BACK)
    done = ready_plans.apply(
        engine,
        data_dir,
        today,
        cause["plan"],
        ready_plans.Choice(days=tuple(cause["days"]), long_day=cause["long_day"]),
        author=author,
        reason=reason,
        lang=lang,
        at=(date.fromisoformat(monday) + timedelta(weeks=1), week),
    )
    return {
        "choice": choice,
        "monday": monday,
        "revision": done["revision"],
        "end": done["end"],
        "replaces_own": done["replaces_own"],
    }
