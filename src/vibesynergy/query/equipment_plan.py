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
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select, true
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

    lifting = (method.settings.get(workout_method.STRENGTH_KIT) or {}).get("equipment") or []
    light = [x for x in workout_method.light_kit(method) if x not in lifting]
    return {
        "swim": workout_method.swim_kit(method),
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
        "today": today.isoformat(),
        "pool_m": equipment.pool_m(choice),
    }


def asked(engine: Engine, args: dict[str, Any], today: date) -> dict[str, Any]:
    """One change the athlete told in the chat, checked: ``items`` he cannot use (from ``from``
    to ``to``, or for good without dates) or can use again (``available``), or the length of
    the pool (``pool_m``). A ValueError says what does not fit."""
    from vibesynergy.query import workout_method

    known = [x for group in groups(workout_method.load(engine)).values() for x in group]
    items = args.get("items") or []
    if not isinstance(items, list) or any(x not in known for x in items):
        raise ValueError(f"items: a list of {', '.join(dict.fromkeys(known))}")
    pool = equipment.validate({"pool_m": args.get("pool_m")})["pool_m"]
    if not items and pool is None:
        raise ValueError("Give items or pool_m.")
    out: dict[str, Any] = {"items": list(dict.fromkeys(items))}
    if pool is not None:
        out["pool_m"] = pool
    first, last = args.get("from"), args.get("to")
    if args.get("available") is True:
        if first or last:
            raise ValueError("available takes no dates: give the period an item is away instead.")
        return {**out, "available": True}
    if first or last:
        if not items or not first or not last:
            raise ValueError("A period needs items, from and to; leave both dates out for good.")
        away = [{"item": x, "from": first, "to": last} for x in out["items"]]
        period = equipment.validate({"away": away})["away"][0]
        if period["to"] < today.isoformat():
            raise ValueError("That period is over.")
        out |= {"from": period["from"], "to": period["to"]}
    return out


def with_change(choice: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    """``choice`` with a change of ``asked`` in it (the form's ``applyChange`` does the same).
    A new period takes the place of what it overlaps for the same item (``replaced``), so an
    absence can also become shorter. "Available again" ends what ``ends`` names."""
    items = change["items"]
    off, away = list(choice.get("off") or []), list(choice.get("away") or [])
    gone = replaced(choice, change)
    if change.get("available"):
        off = [x for x in off if x not in items]
        away = [p for p in away if p not in gone["away"]]
    elif "from" in change:
        off = [x for x in off if x not in items]
        away = [p for p in away if p not in gone["away"]]
        new = [{"item": x, "from": change["from"], "to": change["to"]} for x in items]
        away += [p for p in new if p not in away]
    else:
        off += [x for x in items if x not in off]
    pool = {"pool_m": change["pool_m"]} if "pool_m" in change else {}
    return {**choice, "off": off, "away": away, **pool}


def replaced(choice: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    """What goes with a change: for one with a period the overlapping periods of its items and
    those that are switched off for good; for "available again" the absences it ends
    (``ends``; a form from before those were kept: all of its items)."""
    if change.get("available"):
        ends = change.get("ends")
        away = [
            p
            for p in choice.get("away") or []
            if p["item"] in change["items"]
            and (ends is None or any(_overlap(p, end) for end in ends))
        ]
        return {"away": away, "off": [x for x in choice.get("off") or [] if x in change["items"]]}
    items = change["items"] if "from" in change else []
    away = [
        p
        for p in choice.get("away") or []
        if p["item"] in items
        and p["from"] <= change["to"]
        and p["to"] >= change["from"]
        and (p["from"], p["to"]) != (change["from"], change["to"])
    ]
    return {"away": away, "off": [x for x in choice.get("off") or [] if x in items]}


def _overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["item"] == b["item"] and a["from"] <= b["to"] and a["to"] >= b["from"]


def ends(data_dir: Any, change: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """The absences that "available again" ends, per item: the one of today. A later, separate
    one stays; only an item that is there today loses the ones to come, as nothing else can be
    meant."""
    choice, day = _choice(data_dir), today.isoformat()
    out: list[dict[str, Any]] = []
    for item in change["items"]:
        open_ = [p for p in choice.get("away") or [] if p["item"] == item and p["to"] >= day]
        now = [p for p in open_ if p["from"] <= day]
        out += now if now or item in (choice.get("off") or []) else open_
    return out


def stored_replaced(data_dir: Any, change: dict[str, Any]) -> dict[str, Any]:
    return replaced(_choice(data_dir), change)


def holds(data_dir: Any, change: dict[str, Any]) -> bool:
    """Whether what the athlete stored already says this change."""
    choice = _choice(data_dir)
    return _same(choice, with_change(choice, change))


def swims_with(
    engine: Engine, data_dir: Any, change: dict[str, Any], today: date
) -> dict[str, list[str]]:
    """The days whose swim would go (``left_out``) or come back (``back``) if the athlete saved
    this change. Nothing is written."""
    from vibesynergy.query import plan_model, workout_method

    plan_id = plan_model.current_plan_id(engine)
    if not plan_id:
        return {"left_out": [], "back": []}
    choice = with_change(_choice(data_dir), change)
    own, edited, undone, _ = _history(engine, plan_id, choice)
    first = today + timedelta(days=1)

    def stays(row: dict[str, Any]) -> bool:
        return row["version"] in own or (row["version"] in undone and row["id"] in edited)

    method = replace(workout_method.load(engine), equipment=choice)
    found = _pool_changes(engine, plan_id, method, first, stays, lambda row: False)
    rows = _rows(engine, plan_id, first, date.max, status=None)
    out, back = (sorted(rows[x["id"]]["date"].isoformat() for x in part) for part in found)
    return {"left_out": out, "back": back}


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
    pool_m: float | None = None,
) -> dict[str, Any]:
    """Save the row and let the plan follow (``plan_changes.follow``), also when the choice
    is the stored one: a plan that could not follow the first time does then. ``seen``: the
    choice the form was opened with. ``pool_m``: another length of the pool (None: as it is);
    Garmin's copies of the swims follow it, also when no text of the plan changes."""
    from vibesynergy.query import garmin_strength, plan_changes

    before = _choice(rt.settings.data_dir)
    pool = {} if pool_m is None else {"pool_m": pool_m}
    sent = equipment.validate({"off": off, "away": away, **pool})
    if seen is not None:
        known = equipment.validate({"off": seen["off"], "away": seen["away"]})
        for key in ("off", "away"):
            sent[key] = _merged(before.get(key) or [], known[key], sent[key])
    sent["away"] = [p for p in sent["away"] if p["to"] >= today.isoformat()]
    plan_changes.save_settings(rt.settings.data_dir, {KEY: sent})
    done = plan_changes.follow(
        rt, settings=[KEY], author="athlete", today=today, equipment_before=before
    )
    now = _choice(rt.settings.data_dir)
    if equipment.pool_m(now) != equipment.pool_m(before) and rt.jobs is not None:
        rt.jobs.enqueue(garmin_strength.JOB, {}, dedupe_key=garmin_strength.JOB, priority=5)
    fitted = done.get(KEY) or {}
    return {
        **{k: sent[k] for k in ("off", "away")},
        "pool_m": equipment.pool_m(now),
        "revision": done.get("revision"),
        **{k: fitted.get(k, 0) for k in ("changed", "dropped", "back", "by_hand")},
        "waits": "behind" in done,
        "error": done.get("error"),
    }


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    def said(choice: dict[str, Any]) -> tuple[Any, ...]:
        away = sorted((p["item"], p["from"], p["to"]) for p in choice.get("away") or [])
        pool = equipment.pool_m(choice)
        return sorted(choice.get("off") or []), away, choice.get("weights") or {}, pool

    return said(a) == said(b)


def _history(
    engine: Engine, plan_id: str, choice: dict[str, Any]
) -> tuple[set[int], set[str], set[int], set[int]]:
    """What stays as it is: the plan versions that are the athlete's own edit of one session
    (not everything a revision they agreed to wrote), the sessions they edited so, the versions
    an undo wrote (one of those sessions put back is still their own), and of those the ones
    that undid a revision for exactly this ``choice`` (they stay until the choice changes)."""
    from vibesynergy.query import plan_builder, standing_agreements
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
    own = plan_builder.agreements(engine, plan_id, release=True, asked=False) - set(undos)
    edited, _weeks, _undone = plan_builder.own_edits(engine, plan_id)
    same = {
        n
        for n, revision in undos.items()
        if (kit := (causes.get(revision) or {}).get(KEY)) and _same(kit["after"], choice)
    }
    # A change of the standing agreements wrote over an own edit too: it is still their own.
    return own, edited, set(undos) | standing_agreements.versions(engine, plan_id), same


def _rows(
    engine: Engine, plan_id: str, first: date, last: date, status: str | None = "planned"
) -> dict[str, dict[str, Any]]:
    from vibesynergy.store.schema import plan_session

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == status if status else true(),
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


def _pool_swim(method: Any, row: dict[str, Any], off: set[str]) -> bool:
    """Whether a session is a swim in a pool the athlete cannot use (``off``)."""
    from vibesynergy.query import workout_method
    from vibesynergy.query.plan import family

    pool = set(workout_method.pool_kit(method))
    in_pool = family(row.get("sport")) == "swim" and row.get("sport") != "OpenWaterSwim"
    return in_pool and bool(pool) and pool <= off


def _pool_changes(
    engine: Engine, plan_id: str, method: Any, first: date, stays: Any, undone: Any
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the swims to leave out, the ones to put back) from ``first`` to the end of the plan:
    a swim of the plan's own on a day without a pool, and one that was left out for that on a
    day that has one again and no swim planned since. A fixed moment, a session made by hand, the
    workout of a calendar item and a
    part of a planned multisport stay; a limit that pauses swimming keeps it out,
    and so does an undo of its return (``undone``)."""
    from vibesynergy.query import (
        calendar_items,
        limits,
        multisport,
        plan_builder,
        plan_model,
        workout_method,
    )
    from vibesynergy.query.plan import family
    from vibesynergy.query.plan_revision import LEFT_OUT
    from vibesynergy.store.schema import calendar_item

    versions = workout_method.versions(engine)
    paused = limits.active_rows(engine)
    with engine.connect() as conn:
        linked = calendar_items.linked_sessions(
            [dict(r) for r in conn.execute(select(calendar_item)).mappings()]
        )
    out, back = [], []
    rows = _rows(engine, plan_id, first, date.max, status=None)
    swims: dict[date, int] = {}  # per day the plan version of its newest planned swim
    for r in rows.values():
        if r["status"] == "planned" and family(r["sport"]) == "swim":
            swims[r["date"]] = max(r["version"], swims.get(r["date"], 0))
    for ident, row in rows.items():
        away = _pool_swim(method, row, equipment.unavailable(method.equipment, row["date"]))
        workout = row.get("workout") or {}
        if row["status"] == plan_model.SKIPPED:
            free = swims.get(row["date"], 0) <= row[
                "version"
            ] and "swim" not in limits.paused_sports(paused, row["date"])
            if (
                (workout.get(LEFT_OUT) or {}).get("item") == "pool"
                and not away
                and free
                and not undone(row)
            ):
                back.append({"id": ident, "put_back": True})
        elif (
            away
            and row["status"] == "planned"
            and (workout.get("template") or {}).get("id") != "fixed"
            and multisport.slot_part(row.get("slot")) is None
            and ident not in linked
            and not stays(row)
            and not plan_builder._hand_made(engine, row, versions)
        ):
            out.append({"id": ident, "remove": True, "left_out": {"item": "pool"}})
    return out, back


def _pool_weeks(
    engine: Engine,
    plan_id: str,
    dropped: list[dict[str, Any]],
    back: list[dict[str, Any]],
    undone: set[int],
) -> dict[str, list[dict[str, Any]]]:
    """The weeks' swim hours and swim time targets without ``dropped`` and with ``back``
    (``_pool_changes``); what each swim takes along goes in its mark, so its return gives back
    exactly that. A week the athlete agreed to (an undo is no agreement: ``undone``) keeps its
    hours and target, like in every rebuild; a target with a distance or load stays as it was
    given, and hours or a target set since a swim was left out already say what is wanted."""
    from vibesynergy.query import plan_builder
    from vibesynergy.query.plan_revision import LEFT_OUT
    from vibesynergy.store.schema import (
        plan_revision,
        plan_session,
        plan_target,
        plan_version,
        plan_week,
    )

    agreed = plan_builder.agreements(engine, plan_id) - undone
    with engine.connect() as conn:
        rows = {
            r.id: r
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.id.in_([c["id"] for c in dropped + back]),
                )
            )
        }
        weeks = {
            w.monday: w
            for w in conn.execute(select(plan_week).where(plan_week.c.plan_id == plan_id))
        }
        targets = {
            t.week: t
            for t in conn.execute(
                select(plan_target).where(
                    plan_target.c.plan_id == plan_id, plan_target.c.sport == "swim"
                )
            )
        }
        # Hours or a target set on purpose: ``plan_model.set_week`` and ``set_target``, a
        # concept plan and the AI coach's fine-tuning.
        causes = {
            r.id: r.cause or {}
            for r in conn.execute(
                select(plan_revision.c.id, plan_revision.c.cause).where(
                    plan_revision.c.plan_id == plan_id
                )
            )
        }
        given = set()
        for v in conn.execute(
            select(plan_version.c.n, plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id
            )
        ):
            said = v.summary if isinstance(v.summary, dict) else {}
            cause = causes.get(said.get("revision"), {})
            tuned = "tuning" in said and KEY not in cause
            if {"week", "target"} & set(said) or cause.get("concept") or tuned:
                given.add(v.n)

    def since(found: Any, row: Any) -> bool:
        return found is not None and found.version in given and found.version > row.version

    hours: dict[date, int] = {}  # per Monday the swim hours, in seconds
    times: dict[date, int] = {}  # per Monday the swim target
    for c in [*dropped, *back]:
        row = rows[c["id"]]
        monday = row.date - timedelta(days=row.date.weekday())
        week = weeks.get(monday)
        target = targets.get(week.n) if week is not None else None
        free = week is not None and week.version not in agreed
        planned = (week.hours or {}).get("swim") if week is not None else None
        had = hours.get(monday, round(float(planned or 0) * 3600))
        time_s = times.get(monday, int(target.time_s or 0) if target is not None else 0)
        whole = target is not None and bool(target.distance_m or target.load)
        if c.get("left_out"):
            seconds = int(row.duration_s or 0)
            took = min(had, seconds) if free else 0
            took_target = min(time_s, seconds) if free and not whole else 0
            c["left_out"] |= {"hours_s": took, "target_s": took_target}
        else:
            mark = (row.workout or {}).get(LEFT_OUT) or {}
            took = 0 if week is None or since(week, row) else -int(mark.get("hours_s") or 0)
            took_target = (
                0
                if week is None or whole or since(target, row)
                else -int(mark.get("target_s") or 0)
            )
        if took:
            hours[monday] = had - took
        if took_target:
            times[monday] = time_s - took_target
    return {
        "weeks": [
            {"monday": m, "hours": {**(weeks[m].hours or {}), "swim": round(v / 3600, 2)}}
            for m, v in hours.items()
        ],
        "targets": [{"monday": m, "sport": "swim", "time_s": v or None} for m, v in times.items()],
    }


def lacks(method: Any, row: dict[str, Any]) -> bool:
    """Whether a session asks for something the athlete cannot use that day."""
    from vibesynergy.query import plan_model
    from vibesynergy.query.plan import family

    off = equipment.unavailable(method.equipment, row["date"])
    return bool(off) and (
        _pool_swim(method, row, off)
        or _asks(method, plan_model.session_text(row), off, family(row.get("sport")) or "")
    )


def _by_hand(method: Any, rows: dict[str, dict[str, Any]], changed: set[str]) -> int:
    """How many sessions that stay as they are ask for something the athlete cannot use that
    day."""
    return sum(lacks(method, row) for ident, row in rows.items() if ident not in changed)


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
    revision (or into ``revision``, a replan run's), and leave out or put back the swims the
    pool decides, in the whole plan (``_pool_changes``). ``before``: the choice before the change,
    for the undo. ``near`` (the daily check): only when one of the coming ``near`` days does
    not fit, and never a session the athlete put back. A session the athlete set or moved by
    hand stays as it is, like in every other rebuild."""
    from vibesynergy.query import (
        horizon,
        plan_changes,
        plan_model,
        plan_revision,
        standing_agreements,
        workout_method,
        workout_rerender,
    )

    out: dict[str, Any] = {"revision": revision}
    out |= {"changed": 0, "dropped": 0, "back": 0, "by_hand": 0}
    plan_id = plan_model.current_plan_id(engine)
    read_at = plan_model.version_now(engine, plan_id)
    if not plan_id:
        return out
    first, last = today + timedelta(days=1), today + timedelta(days=DAYS)
    rows = _rows(engine, plan_id, first, last)
    choice = _choice(data_dir)
    own, edited, undone, put_back = _history(engine, plan_id, choice)
    method = standing_agreements.athlete(engine, workout_method.load(engine), data_dir)

    def stays(row: dict[str, Any]) -> bool:
        version = row["version"]
        if version in own or (version in undone and row["id"] in edited):
            return True
        return near is not None and version in put_back

    dropped, back = _pool_changes(
        engine,
        plan_id,
        method,
        first,
        stays,
        lambda row: near is not None and row["version"] in put_back,
    )
    # A swim that comes back follows what the athlete can use now, like a planned one.
    returning = {c["id"] for c in back}
    rows |= {
        k: r
        for k, r in _rows(engine, plan_id, first, date.max, status=plan_model.SKIPPED).items()
        if k in returning
    }
    found = workout_rerender.changes(
        engine,
        first,
        today,
        last=last,
        only_equipment=True,
        data_dir=data_dir,
        also=returning,
    )["changes"]
    if returning:  # and a limit added or ended while it was out, in the whole plan
        done = {c["session_id"] for c in found}
        for c in workout_rerender.changes(
            engine, first, today, only_limits=True, data_dir=data_dir, also=returning
        )["changes"]:
            if c["session_id"] not in returning - done:
                continue
            if c.get("remove"):  # the limits leave nothing of it
                back = [b for b in back if b["id"] != c["session_id"]]
            else:
                found.append(c)
        returning = {b["id"] for b in back}
    gone = {c["id"] for c in dropped}
    found = [
        c
        for c in found
        if (row := rows.get(c["session_id"])) and row["id"] not in gone and not stays(row)
    ]
    near_rows = {k: r for k, r in rows.items() if r["date"] <= last}
    out["by_hand"] = _by_hand(method, near_rows, {c["session_id"] for c in found} | gone)
    if near is not None and not dropped and not back:
        soon = (today + timedelta(days=near)).isoformat()
        if not any(c["date"] <= soon for c in found):
            return out
    if not found and not dropped and not back:
        return out
    sessions = [
        *dropped,
        *(c for c in back if c["id"] not in {x["session_id"] for x in found}),
        *(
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
        ),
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
        **(_pool_weeks(engine, plan_id, dropped, back, undone) if dropped or back else {}),
        "language": plan_changes.plan_language(data_dir),
        "read_at": read_at,
    }
    if revision:
        plan_revision.amend(engine, int(revision), equipment=kit, **shared)
    else:
        out["revision"] = plan_revision.apply(engine, cause=cause, **shared).get("revision")
    out |= {
        "changed": len([c for c in found if c["session_id"] not in returning]),
        "dropped": len(dropped),
        "back": len(back),
    }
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
    if done["revision"] and rt.jobs is not None:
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
    with prefs.LOCK:
        if not _same(_choice(data_dir), kit["after"]):
            return False
        stored = {**plan_builder.chosen_settings(data_dir), KEY: kit["before"]}
        prefs.save(data_dir, {"plan_builder": stored})
    return True
