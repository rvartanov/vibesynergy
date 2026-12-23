"""The plan follows what the athlete can use (#256): the row "What you can use" under
Training → Gear, and an AI coach's change of only the equipment.

A change is saved in the plan builder settings (``equipment``) and the planned sessions of
the coming ``DAYS`` days are written again from their templates (``workout_rerender``), as
one plan revision. The season is not rebuilt, and only a session whose text the equipment
decides changes: one written, set or moved by hand stays (``by_hand`` counts those that still
ask for something the athlete cannot use). The revision's cause carries the choice before and
after, so its undo also puts the choice back (``restore``).

Later sessions follow when they come near (``keep``, once a day): as soon as one in the
coming ``NEAR`` days does not fit, the whole window is written again in one revision, so
there is at most about one a week. A session the athlete put back with an undo stays.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.query import equipment

log = logging.getLogger(__name__)

KEY = "equipment"  # in the plan builder settings, and in a revision's cause
DAYS = 14
NEAR = 7
AUTHOR = "vibesynergy"
REASON = "Adapted to the equipment you can use"


def _choice(data_dir: Any) -> dict[str, Any]:
    from vibesynergy.query import plan_builder

    return plan_builder.chosen_settings(data_dir).get(KEY) or {}


def groups(method: Any) -> dict[str, list[str]]:
    """The items to tick, each once: per kind of session what the method's sessions need."""
    from vibesynergy.query import workout_method

    swim = (method.settings.get(workout_method.SWIM_DRILLS) or {}).get("equipment") or []
    lifting = (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("equipment") or []
    light = [x for x in workout_method.light_kit(method) if x not in lifting]
    return {"swim": list(swim), "strength": list(lifting), "light": light}


def page(engine: Engine, data_dir: Any, today: date) -> dict[str, Any]:
    """The row's form: the items per group, what is switched off and the periods that are not
    over yet."""
    from vibesynergy.query import workout_method

    choice = _choice(data_dir)
    return {
        "groups": groups(workout_method.load(engine)),
        "off": list(choice.get("off") or []),
        "away": [p for p in choice.get("away") or [] if p["to"] >= today.isoformat()],
        "days": DAYS,
    }


def save(rt: Any, off: list[str], away: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """Save the row and let the plan follow (``plan_changes.follow``)."""
    from vibesynergy.query import plan_changes

    before = _choice(rt.settings.data_dir)
    saved = plan_changes.save_settings(
        rt.settings.data_dir, {KEY: equipment.validate({"off": off, "away": away})}
    )
    after = _choice(rt.settings.data_dir)
    if not saved["changed"] or _same(before, after):
        return {"revision": None, "changed": 0, "by_hand": 0}
    done = plan_changes.follow(
        rt, settings=[KEY], author="athlete", today=today, equipment_before=before
    )
    fitted = done.get(KEY) or {}
    return {
        "revision": done.get("revision"),
        "changed": fitted.get("changed", 0),
        "by_hand": fitted.get("by_hand", 0),
        "waits": "behind" in done,
        "error": done.get("error"),
    }


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    def said(choice: dict[str, Any]) -> tuple[Any, ...]:
        away = sorted((p["item"], p["from"], p["to"]) for p in choice.get("away") or [])
        return sorted(choice.get("off") or []), away, choice.get("weights") or {}

    return said(a) == said(b)


def _undos(engine: Engine, plan_id: str, choice: dict[str, Any]) -> tuple[set[int], set[int]]:
    """The plan versions an undo wrote: all of them, and those that put sessions back from
    exactly this ``choice`` (what the athlete put back stays, until the choice changes)."""
    from vibesynergy.store.schema import plan_revision, plan_version

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_version.c.n, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id
            )
        ).all()
        undos = {
            r.n: r.summary["revert"]
            for r in rows
            if isinstance(r.summary, dict) and "revert" in r.summary
        }
        causes = dict(
            conn.execute(
                select(plan_revision.c.id, plan_revision.c.cause).where(
                    plan_revision.c.id.in_(set(undos.values()))
                )
            ).all()
        )
    same = {
        n
        for n, revision in undos.items()
        if (kit := (causes.get(revision) or {}).get(KEY)) and _same(kit["after"], choice)
    }
    return set(undos), same


def _still_asks(method: Any, change: dict[str, Any]) -> bool:
    """Whether a session that stays, with ``change`` what it would have become, asks for
    something the athlete cannot use that day."""
    from vibesynergy.query import workout_method

    if equipment.touched(change["description"]):
        return True
    swim = (method.settings.get(workout_method.SWIM_DRILLS) or {}).get("equipment") or []
    off = equipment.unavailable(method.equipment, date.fromisoformat(change["date"]))
    return change["template"]["id"] == "swim_technique" and bool(off & set(swim))


def _rows(engine: Engine, plan_id: str, first: date, last: date) -> dict[str, dict[str, Any]]:
    from vibesynergy.store.schema import plan_session

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == "planned",
                plan_session.c.date >= first,
                plan_session.c.date <= last,
            )
        ).mappings()
        return {r["id"]: dict(r) for r in rows}


def _by_hand(method: Any, rows: dict[str, dict[str, Any]], changed: set[str]) -> int:
    """How many sessions with their own text still name a strength exercise the athlete
    cannot do that day."""
    from vibesynergy.query import plan_model, workout_method

    needs = (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("needs") or {}
    count = 0
    for ident, row in rows.items():
        off = equipment.unavailable(method.equipment, row["date"])
        if not off or ident in changed:
            continue
        codes = {x.split(" ", 1)[0] for x in plan_model.session_text(row).splitlines() if x}
        count += any(set(needs[code]["any"]) <= off for code in codes & set(needs))
    return count


def fit(
    engine: Engine,
    data_dir: Any,
    today: date,
    *,
    author: str,
    reason: str,
    before: dict[str, Any] | None = None,
    near: int | None = None,
    revision: int | None = None,
) -> dict[str, Any]:
    """Write the planned sessions of the coming ``DAYS`` days again for the equipment, as one
    revision (or into ``revision``, a replan run's). ``before``: the choice before the change,
    for the undo. ``near`` (the daily check): only when one of the coming ``near`` days does
    not fit, and never a session the athlete put back. A session the athlete set or moved by
    hand stays as it is, like in every other rebuild."""
    from vibesynergy.query import (
        horizon,
        plan_builder,
        plan_changes,
        plan_model,
        plan_revision,
        workout_method,
        workout_rerender,
    )

    out: dict[str, Any] = {"revision": revision, "changed": 0, "by_hand": 0}
    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        return out
    first, last = today + timedelta(days=1), today + timedelta(days=DAYS)
    rows = _rows(engine, plan_id, first, last)
    found = workout_rerender.changes(
        engine, first, today, last=last, only_equipment=True, data_dir=data_dir
    )["changes"]
    choice = _choice(data_dir)
    undos, put_back = _undos(engine, plan_id, choice)
    # The athlete's own edits, not everything a revision they agreed to wrote, or an undo.
    own = plan_builder.agreements(engine, plan_id, release=True) - undos
    found = [c for c in found if c["session_id"] in rows]
    version = {c["session_id"]: rows[c["session_id"]]["version"] for c in found}
    method = equipment.athlete(workout_method.load(engine), data_dir)
    out["by_hand"] = _by_hand(method, rows, set(version)) + sum(
        version[c["session_id"]] in own and _still_asks(method, c) for c in found
    )
    kept = own | (put_back if near is not None else set())
    found = [c for c in found if version[c["session_id"]] not in kept]
    if near is not None:
        soon = (today + timedelta(days=near)).isoformat()
        if not any(c["date"] <= soon for c in found):
            return out
    if not found:
        return out
    sessions = [
        {
            "id": c["session_id"],
            "date": date.fromisoformat(c["date"]),
            "name": c["name"],
            "sport": c["sport"],
            "description": c["description"],
            "template": c["template"],
            "slot": rows[c["session_id"]].get("slot"),
            **{
                k: v
                for k in ("layer", "origin")
                if (v := (rows[c["session_id"]].get("workout") or {}).get(k))
            },
        }
        for c in found
    ]
    item = {"kind": "settings", "settings": [KEY], "text": reason}
    cause: dict[str, Any] = {
        "kind": "settings",
        "kinds": ["settings"],
        "text": reason,
        "items": [item],
    }
    kit = {"after": choice} | ({"before": before} if before is not None else {})
    cause[KEY] = kit
    shared: dict[str, Any] = {
        "reason": reason,
        "author": author,
        "today": today,
        "horizon_end": horizon.window(data_dir, today)[1],
        "sessions": sessions,
        "language": plan_changes.plan_language(data_dir),
    }
    if revision:
        plan_revision.amend(engine, int(revision), equipment=kit, **shared)
    else:
        out["revision"] = plan_revision.apply(engine, cause=cause, **shared).get("revision")
    out["changed"] = len(sessions)
    return out


def keep(rt: Any, today: date | None = None) -> dict[str, Any] | None:
    """Once a day: the sessions that came near follow the equipment too."""
    from vibesynergy import i18n
    from vibesynergy.coach_runner import replan
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import plan_model

    if replan.running(rt) is not None:
        return None  # tomorrow again
    done = fit(
        rt.engine,
        rt.settings.data_dir,
        today or today_in(rt.settings.timezone),
        author=AUTHOR,
        reason=i18n.for_settings(rt.settings)(REASON),
        near=NEAR,
    )
    if done["changed"] and rt.jobs is not None:
        plan_model.mirror_soon(rt.jobs)
    return done


def restore(engine: Engine, data_dir: Any, revision: int) -> bool:
    """After the undo of a revision (``plan_revision.revert``): when a change of the
    equipment caused it and nothing changed since, the choice of before comes back too."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_builder
    from vibesynergy.store.schema import plan_revision

    with engine.connect() as conn:
        cause = conn.execute(
            select(plan_revision.c.cause).where(plan_revision.c.id == int(revision))
        ).scalar()
    kit = (cause or {}).get(KEY)
    if data_dir is None or not isinstance(kit, dict) or "before" not in kit:
        return False
    if not _same(_choice(data_dir), kit["after"]):
        return False
    stored = {**plan_builder.chosen_settings(data_dir), KEY: kit["before"]}
    prefs.save(data_dir, {"plan_builder": stored})
    return True
