"""Full AI mode (#844), step 4 beyond the plan horizon: a change to the weeks after it.

At level ``plan`` the holder may submit a concept plan of its own (``plan_concepts``) without
asking, as one plan revision with one Undo, however many weeks it touches. The concept already
gives what the design asks for: a place to work without touching the plan, the plan checks on
the result, and the change per week. This module only decides whether it may apply by itself.

Everything or nothing: one item that may not change holds the whole concept, which then stays
a concept the athlete can apply. The limits are those of ``full_ai_changes``, with the changed
plan measured as a whole, so two halves of one change are never judged apart.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select

from vibesynergy.query import full_ai_changes as rules
from vibesynergy.store.schema import plan_session, plan_target, plan_week

HELD = {
    "inside_horizon": "it also changes days inside the plan horizon: change those one by one "
    "with the session tools",
    "findings": "the plan checks have open findings: fix each, or accept it with a reason "
    "(vibesynergy_plan_concept_mark) and name it to the athlete",
    "question": "a question to the athlete is still open",
    "no_plan": "a first plan is the athlete's own choice",
}


def held_text(codes: list[str]) -> str:
    return "; ".join(HELD.get(c) or rules.held_text([c]) for c in codes)


def _day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _stored(engine: Any, plan_id: str) -> tuple[list[dict], list[dict], list[dict]]:
    with engine.connect() as conn:

        def rows(table: Any) -> list[dict[str, Any]]:
            found = conn.execute(select(table).where(table.c.plan_id == plan_id)).mappings()
            return [dict(r) for r in found]

        return rows(plan_week), rows(plan_target), rows(plan_session)


def _per_week(sessions: list[dict[str, Any]]) -> dict[tuple[date, str], dict[str, float]]:
    """Planned time and distance per week and sport."""
    out: dict[tuple[date, str], dict[str, float]] = {}
    for s in sessions:
        if s["status"] != "planned":
            continue
        key = (rules.monday_of(s["date"]), rules.family_of(s))
        sums = out.setdefault(key, {"duration_s": 0.0, "distance_m": 0.0})
        for field in sums:
            sums[field] += float(s.get(field) or 0)
    return out


def _ownership(rt: Any, plan_id: str, changes: dict[str, list], stored: Any) -> bool:
    """Whether it touches a session, week or target the athlete set, edited or approved."""
    weeks, targets, sessions = stored
    own, mine = rules.athletes_versions(rt.engine, plan_id)
    his_sessions, numbers = rules.put_back(rt.engine, plan_id)
    week_version = {w["n"]: w["version"] for w in weeks}
    target_version = {(t["week"], t["sport"]): t["version"] for t in targets}
    row = {s["id"]: s for s in sessions}
    held = {t["week"] for t in targets if t["version"] in own}
    for item in changes["weeks"]:
        if week_version.get(item["week"]) in own or item["week"] in numbers:
            return True
        # Beside its note a week is its targets, so those he set hold it too.
        was, now = item["before"] or {}, item["after"] or {}
        if item["week"] in held and any(was.get(k) != now.get(k) for k in {*was, *now} - {"note"}):
            return True
    his_weeks = {w["monday"] for w in weeks if w["version"] in own or w["n"] in numbers}
    for item in changes["sessions"]:
        for state in (item["before"], item["after"]):
            if state is not None and rules.monday_of(_day(state["date"])) in his_weeks:
                return True
    for item in changes["targets"]:
        key = (item["week"], item["sport"])
        if week_version.get(item["week"]) in own or target_version.get(key) in own:
            return True
        if item["week"] in numbers:
            return True
    return any(
        item["id"] in his_sessions
        or (item["id"] in row and rules.athletes_session(rt, row[item["id"]], own, mine))
        for item in changes["sessions"]
    )


def _volume(rt: Any, changes: dict[str, list], stored: Any) -> tuple[list[str], bool]:
    """``(why not, whether any week gets more)``: each sport's sessions within its week's
    target, and each week within the hours the athlete has."""
    from vibesynergy.query import plan_builder, plan_revision, plan_week_hours

    weeks, targets, sessions = stored
    planned = [s for s in sessions if s["status"] == "planned"]
    weeks_after, sessions_after = plan_revision.overlay(weeks, planned, changes)
    out: list[str] = []
    more = False

    goal_before = {(t["week"], t["sport"]): t for t in targets}
    goal_after: dict[tuple[int, str], dict[str, Any]] = dict(goal_before)
    for item in changes["targets"]:
        goal_after[(item["week"], item["sport"])] = item["after"] or {}
    hours_before = {w["n"]: w.get("hours") or {} for w in weeks}
    hours_after = {w["n"]: w.get("hours") or {} for w in weeks_after}
    number = {w["monday"]: w["n"] for w in weeks_after}

    # Hours and targets of the week, against the hours the athlete has.
    chosen = plan_builder.chosen_settings(rt.settings.data_dir)
    most = chosen.get("hours_max")
    known = isinstance(most, (int, float)) and not isinstance(most, bool)
    covers = plan_week_hours.covers_of(chosen)
    sports = {t["sport"] for t in targets} | {k for h in hours_before.values() for k in h}
    for n in {i["week"] for kind in ("weeks", "targets") for i in changes[kind]}:
        raised = set()
        for (week, sport), goal in goal_after.items():
            old = goal_before.get((week, sport)) or {}
            up = {
                k for k in ("time_s", "distance_m", "load") if rules.raises(old.get(k), goal.get(k))
            }
            if week == n and up:
                raised.add(sport)
                if rules.outruns(old, goal):
                    out.append("hours_unknown")
        old_hours, new_hours = hours_before.get(n, {}), hours_after.get(n, {})
        raised |= {k for k, v in new_hours.items() if float(v or 0) > float(old_hours.get(k) or 0)}
        if not raised:
            continue
        more = True
        if raised - sports:
            out.append("no_target")  # a sport his plan does not have
        counted = {k for k in raised if plan_week_hours.counts({"sport": k}, (), covers)}
        if not known or counted != raised:
            out.append("hours_unknown")
            continue
        time = {s: float(g.get("time_s") or 0) / 3600 for (w, s), g in goal_after.items() if w == n}
        total = sum(
            max(time.get(k, 0), float(new_hours.get(k) or 0))
            for k in set(time) | set(new_hours)
            if plan_week_hours.counts({"sport": k}, (), covers)
        )
        if known and total > float(most or 0) + rules.SLACK_S / 3600:
            out.append("hours")

    # Sessions, against the targets the week then has.
    for item in changes["sessions"]:
        now, was = item["after"], item["before"]
        if now is None or now["status"] != "planned":
            continue
        family, n = rules.family_of(now), number.get(rules.monday_of(_day(now["date"])), 0)
        goal, hours = goal_after.get((n, family)) or {}, hours_after.get(n, {}).get(family)
        same = was if was and rules.family_of(was) == family else None
        if rules.unmeasured(same, now, rules.ceiling(goal, hours)):
            out.append("no_target")
    before, after = _per_week(planned), _per_week(sessions_after)
    for (monday, family), sums in after.items():
        old = before.get((monday, family), {"duration_s": 0.0, "distance_m": 0.0})
        if all(sums[k] <= old[k] for k in sums):
            continue
        more = True
        n = number.get(monday, 0)
        goal, hours = goal_after.get((n, family)) or {}, hours_after.get(n, {}).get(family)
        why = rules.over_ceiling(old, sums, rules.ceiling(goal, hours))
        if why:
            out.append(why)
    for monday in {monday for monday, _family in after}:
        in_week = [
            [s for s in rows if rules.monday_of(_day(s["date"])) == monday]
            for rows in (planned, sessions_after)
        ]
        if rules.over_hours(rt, *in_week):
            out.append("hours")
    return out, more


def blockers(
    rt: Any, level: str, concept_id: int, *, today: date, horizon: tuple[date, date]
) -> list[str]:
    """Why the holder's own concept does not apply by itself; empty when it may."""
    from vibesynergy.query import chat_approval, plan_concepts, plan_model

    if level != rules.PLAN:
        return ["level"]
    found = plan_concepts.get(rt.engine, concept_id)
    plan_id = found["plan_id"]
    stored = _stored(rt.engine, plan_id)
    if not stored[0] and not stored[2]:
        return ["no_plan"]
    checked = plan_concepts.check(
        rt.engine, rt.settings.data_dir, concept_id, today=today, horizon_end=horizon[1]
    )
    out: list[str] = []
    states = {f["status"] for f in checked["findings"]}
    if plan_concepts.OPEN_FINDING in states:
        out.append("findings")
    if plan_concepts.ASKED in states:
        out.append("question")
    changes = plan_concepts.changes(rt.engine, concept_id, today=today, horizon_end=horizon[1])

    mondays = [_day(i["monday"]) for kind in ("weeks", "targets") for i in changes[kind]]
    states_after = [i["after"] for i in changes["sessions"] if i["after"]]
    states_before = [i["before"] for i in changes["sessions"] if i["before"]]
    days = {_day(s["date"]) for s in (*states_before, *states_after)}
    if any(day <= horizon[1] for day in (*mondays, *days)):
        out.append("inside_horizon")
    if _ownership(rt, plan_id, changes, stored):
        out.append("athlete")
    if any(rules.race_day(rt, day) for day in days):
        out.append("race")
    for state in states_after:
        day = _day(state["date"])
        if state["status"] != "planned":
            continue
        if rules.blocked_day(rt, day):
            out.append("rest_day")
        if rules.paused(rt, day, state):
            out.append("limit")
        floor = chat_approval._floor_blocker(  # pyright: ignore[reportPrivateUsage]
            rt, day, state["name"], state.get("sport"), plan_model.session_text(state)
        )
        if floor:
            out.append(floor)
    volume, more = _volume(rt, changes, stored)
    # As for one session: after its own diary entry only an easier one applies by itself.
    more = more or any(
        i["after"]
        and i["after"]["status"] == "planned"
        and not rules.easier(i["before"], i["after"])
        for i in changes["sessions"]
    )
    out += volume
    subjects = rules.revision_subjects(changes)
    with rt.engine.connect() as conn:
        if more and rules.wrote_diary(conn):
            out.append("diary")
        if rules.undone(conn, plan_id, subjects):
            out.append("undone")
        if rules.rejected(conn, rules.SESSION_TOOLS[0], subjects) or rules.rejected(
            conn, rules.WEEK, subjects
        ):
            out.append("rejected")
    return list(dict.fromkeys(out))
