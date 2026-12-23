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
import re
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
# A step's power target in a workout's text: "- 15m 50-65%", not "60-75% LTHR".
_POWER = re.compile(r"^- .*\d%(?!\s*(?:LTHR|HR|Pace))|^- .*\d+\s*[wW]\b")
REASON = "Adapted to the equipment you can use"


def _choice(data_dir: Any) -> dict[str, Any]:
    from vibesynergy.query import plan_builder

    return plan_builder.chosen_settings(data_dir).get(KEY) or {}


def weighed(data_dir: Any, before: dict[str, Any] | None) -> bool:
    """Whether the athlete's own weights are others than ``before`` (None: not known)."""
    return before is not None and (_choice(data_dir).get("weights") or {}) != (
        before.get("weights") or {}
    )


def groups(method: Any) -> dict[str, list[str]]:
    """The items to tick, each once: per kind of session what the method's sessions need."""
    from vibesynergy.query import workout_method

    swim = (method.settings.get(workout_method.SWIM_DRILLS) or {}).get("equipment") or []
    lifting = (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("equipment") or []
    light = [x for x in workout_method.light_kit(method) if x not in lifting]
    return {
        "swim": list(swim),
        "run": workout_method.run_kit(method),
        "ride": workout_method.ride_kit(method),
        "strength": list(lifting),
        "light": light,
    }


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


def _merged(stored: list[Any], seen: list[Any], sent: list[Any]) -> list[Any]:
    """``sent`` over ``stored``: what the form changed since ``seen``; what someone else (the
    AI coach) stored in the meantime stays."""
    return [x for x in stored if x in sent or x not in seen] + [
        x for x in sent if x not in stored and x not in seen
    ]


def save(
    rt: Any,
    off: list[str],
    away: list[dict[str, Any]],
    today: date,
    seen: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save the row and let the plan follow (``plan_changes.follow``), also when the choice
    is the stored one: a plan that could not follow the first time does then. ``seen``: the
    choice the form was opened with."""
    from vibesynergy.query import plan_changes

    before = _choice(rt.settings.data_dir)
    sent = equipment.validate({"off": off, "away": away})
    if seen is not None:
        known = equipment.validate({"off": seen["off"], "away": seen["away"]})
        for key in ("off", "away"):
            sent[key] = _merged(before.get(key) or [], known[key], sent[key])
    sent["away"] = [p for p in sent["away"] if p["to"] >= today.isoformat()]
    plan_changes.save_settings(rt.settings.data_dir, {KEY: sent})
    done = plan_changes.follow(
        rt, settings=[KEY], author="athlete", today=today, equipment_before=before
    )
    fitted = done.get(KEY) or {}
    return {
        **{k: sent[k] for k in ("off", "away")},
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


def _history(
    engine: Engine, plan_id: str, choice: dict[str, Any]
) -> tuple[set[int], set[str], set[int], set[int]]:
    """What stays as it is: the plan versions that are the athlete's own edit of one session
    (not everything a revision they agreed to wrote), the sessions they edited so, the versions
    an undo wrote (one of those sessions put back is still their own), and of those the ones
    that undid a revision for exactly this ``choice`` (they stay until the choice changes)."""
    from vibesynergy.query import plan_builder
    from vibesynergy.store.schema import plan_revision, plan_version

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_version.c.n, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id
            )
        ).all()
        summaries = {r.n: r.summary for r in rows if isinstance(r.summary, dict)}
        undos = {n: s["revert"] for n, s in summaries.items() if "revert" in s}
        causes = dict(
            conn.execute(
                select(plan_revision.c.id, plan_revision.c.cause).where(
                    plan_revision.c.id.in_(set(undos.values()))
                )
            ).all()
        )
    own = plan_builder.agreements(engine, plan_id, release=True) - set(undos)
    edited = set()
    for n in own & set(summaries):
        said = summaries[n]
        edited.add(said.get("session") or said.get("put_back") or (said.get("move") or [None])[0])
    same = {
        n
        for n, revision in undos.items()
        if (kit := (causes.get(revision) or {}).get(KEY)) and _same(kit["after"], choice)
    }
    return own, edited - {None}, set(undos), same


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


def _asks(method: Any, text: str, off: set[str], sport: str = "") -> bool:
    """Whether a session's text asks for something in ``off``: a strength exercise by its
    Garmin code, a mobility or core exercise by its label, a swim drill by its cue, a ride by a
    power target, a run by the uphill cue of a hill session."""
    from vibesynergy.query import workout_method

    lines = [x.strip() for x in text.splitlines() if x.strip() and not equipment.touched(x)]
    if sport == "ride":
        power = set(workout_method.ride_kit(method))
        return bool(power) and power <= off and any(_POWER.search(x) for x in lines)
    if sport == "run":
        flat = method.settings.get(workout_method.RUN_FLAT) or {}
        if not off & set(flat.get("equipment") or []):
            return False
        steps = [method.values(t).get("steps") or {} for t in flat["templates"] if method.has(t)]
        said = [cue for s in steps if (cue := (s.get("work") or {}).get("cue"))]
        uphill = {workout_method.word(cue, lang) for cue in said for lang in workout_method.LANGS}
        return any(x.startswith(f"- {cue} ") for cue in uphill for x in lines)
    needs = (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("needs") or {}
    if {"sport mobility", "sport core"} & set(lines):  # their exercises name their own kit
        needs = {}
    if any(set(needs[c]["any"]) <= off for c in {x.split(" ", 1)[0] for x in lines} & set(needs)):
        return True
    labels = {
        f'"{label}"'
        for values in method.templates.values()
        for exercise in values.get("exercises") or []
        if (kit := exercise.get("kit")) and set(kit["any"]) <= off
        for label in exercise["label"].values()
    }
    if any(label in x for label in labels for x in lines):
        return True
    focus = (method.settings.get(workout_method.SWIM_DRILLS) or {}).get("focus") or {}
    cues = {
        cue
        for item in focus.values()
        for part, words in [
            *((d, d["cue"]) for d in item.get("drills") or []),
            *((h, {k: h[k] for k in ("nl", "en")}) for h in [item.get("hundred")] if h),
        ]
        if off & set(part.get("equipment") or [])
        for cue in words.values()
    }
    return any(x.startswith(f"- {cue} ") for cue in cues for x in lines)


def _by_hand(method: Any, rows: dict[str, dict[str, Any]], changed: set[str]) -> int:
    """How many sessions that stay as they are ask for something the athlete cannot use that
    day."""
    from vibesynergy.query import plan_model
    from vibesynergy.query.plan import family

    return sum(
        _asks(method, plan_model.session_text(row), off, family(row.get("sport")) or "")
        for ident, row in rows.items()
        if ident not in changed and (off := equipment.unavailable(method.equipment, row["date"]))
    )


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
    own, edited, undone, put_back = _history(engine, plan_id, choice)
    method = equipment.athlete(workout_method.load(engine), data_dir)

    def stays(ident: str) -> bool:
        version = rows[ident]["version"]
        if version in own or (version in undone and ident in edited):
            return True
        return near is not None and version in put_back

    found = [c for c in found if c["session_id"] in rows and not stays(c["session_id"])]
    out["by_hand"] = _by_hand(method, rows, {c["session_id"] for c in found})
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
