"""Ready-made plans without the AI coach (#430, docs/plan-methods/ready-made-plans.md).

The content is authored, one TOML file per plan in ``ready_plans/``: weeks of sessions that
point to workout-method templates of the knowledge base (relative targets only). This module
only places them: the weeks before a race or after a start date, the sessions on the
athlete's training days. Putting a plan in the calendar is one plan revision, so it has a
preview, one undo, and the plan it replaces comes back with that undo.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from itertools import combinations
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from vibesynergy.query import (
    calendar_items,
    kb_language,
    kb_seeds,
    limits,
    plan_model,
    plan_revision,
    races,
    standing_agreements,
    workout_library,
    workout_method,
    workout_rerender,
)
from vibesynergy.query.plan import family
from vibesynergy.store.schema import calendar_item, plan_session, plan_week

DIR = Path(__file__).resolve().parents[1] / "ready_plans"
#: ``workout.origin`` of a session a ready-made plan wrote: ``ready:<id>@<version>``.
ORIGIN = "ready:"
ROLES = ("long", "key", "easy", "strength")
TOWARD_A_RACE = ("10k", "half")  # the goals of the fixed plans a plan template stands in for


class Unfit(ValueError):
    """A plan that does not fit the choices; ``reason`` is what the portal words."""

    def __init__(self, reason: dict[str, Any]) -> None:
        super().__init__(f"this plan does not fit: {reason['key']}")
        self.reason = reason


@dataclass(frozen=True)
class Choice:
    """The athlete's choices: a start date or a race date, training weekdays (0 = Monday)
    and the day of the long session."""

    days: tuple[int, ...]
    long_day: int
    start: date | None = None
    race: date | None = None


@cache
def load() -> dict[str, dict[str, Any]]:
    """The shipped plans by id, shortest goal first."""
    found = [tomllib.loads(p.read_text(encoding="utf-8")) for p in DIR.glob("*.toml")]
    found.sort(
        key=lambda f: (
            f["plan"]["sport"] != "run",
            not f["plan"].get("steps"),  # who still has to start comes first
            f["plan"]["weeks"],
        )
    )
    return {f["plan"]["id"]: {**f["plan"], "week": f["week"]} for f in found}


def offered() -> dict[str, dict[str, Any]]:
    """The plans to choose from. With plan templates on these make the plans toward a race, so
    the fixed ones for it are not offered; one that is in the calendar stays there."""
    from vibesynergy.query import template_season

    fixed = TOWARD_A_RACE if template_season.enabled() else ()
    return {ident: plan for ident, plan in load().items() if plan["goal"] not in fixed}


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _next_monday(day: date) -> date:
    """``day`` when it is a Monday, else the Monday after it."""
    return day + timedelta(days=(7 - day.weekday()) % 7)


def first_monday(plan: dict[str, Any], choice: Choice, today: date) -> date:
    """The Monday week 1 starts on. A race date counts back (the race is in the last week),
    a start date counts forward. Never this week's past: today and earlier do not change."""
    earliest = _next_monday(today + timedelta(days=1))
    if choice.race is not None:
        monday = _monday(choice.race) - timedelta(weeks=plan["weeks"] - 1)
        if monday < earliest:
            available = max(0, (_monday(choice.race) - earliest).days // 7 + 1)
            raise Unfit({"key": "weeks", "need": plan["weeks"], "have": available})
        return monday
    return max(_next_monday(choice.start or earliest), earliest)


def lead_weeks(plan: dict[str, Any], count: int) -> list[dict[str, Any]]:
    """``count`` weeks before the plan's own week 1, for a race further away than the plan is
    long: its first block, up to and with the first recovery week, over and over, so the level
    stays where the plan begins and the last of them is that recovery week."""
    if count <= 0:
        return []
    kinds = [w["kind"] for w in plan["week"]]
    block = plan["week"][: kinds.index("recovery") + 1 if "recovery" in kinds else 1]
    return (block * (count // len(block) + 1))[-count:]


def main_race(engine: Engine, today: date) -> dict[str, Any] | None:
    """The race to plan around: the first A race ahead of a sport the offered plans have, else
    the first race of one. A plan with steps has no race."""
    sports = {p["sport"] for p in offered().values() if not p.get("steps")}
    ahead = [
        r
        for r in races.rows(engine, today, since=today + timedelta(days=1))
        if r.get("sport") is None or family(r["sport"]) in sports
    ]
    found = next((r for r in ahead if r.get("priority") == "A"), ahead[0] if ahead else None)
    return found and {"name": found["title"], "date": str(found["date"])[:10]}


def unfit(plan: dict[str, Any], choice: Choice, today: date) -> dict[str, Any] | None:
    """Why this plan does not fit the choices, or None."""
    if len(choice.days) < plan["min_days"]:
        return {"key": "days", "need": plan["min_days"], "have": len(choice.days)}
    if plan.get("steps"):
        if choice.race is not None:  # it has no race to build toward, and its end can move
            return {"key": "no_race"}
        if not apart(choice.days, plan["min_days"]):
            return {"key": "apart", "need": plan["min_days"]}
    try:
        first_monday(plan, choice, today)
    except Unfit as exc:
        return exc.reason
    return None


def _distance(a: int, b: int) -> int:
    return min((a - b) % 7, (b - a) % 7)


def apart(days: tuple[int, ...], count: int) -> tuple[int, ...]:
    """The first ``count`` of the athlete's weekdays with a day of rest between each of them,
    the most even spread first; empty when there are none."""

    def least(chosen: tuple[int, ...]) -> int:
        return min(_distance(a, b) for a, b in combinations(chosen, 2))

    best = max(combinations(sorted(days), count), key=least, default=())
    return best if best and least(best) >= 2 else ()


def place(sessions: list[dict[str, Any]], days: list[int], long_day: int) -> list[tuple[int, dict]]:
    """One session a day: the highest priority that fits the days (the lowest drop first),
    the long one on its day, then each next one as far as can be from the hard ones."""
    kept = sorted(sessions, key=lambda s: s["priority"])[: len(days)]
    free = sorted(days)
    hard: list[int] = []
    out: list[tuple[int, dict]] = []
    for session in kept:
        role = session["role"]
        if role == "long" and long_day in free:
            day = long_day
        else:
            others = [d for d in free if d != long_day] or free
            day = max(others, key=lambda d: (min((_distance(d, h) for h in hard), default=7), -d))
        free.remove(day)
        if role in ("long", "key"):
            hard.append(day)
        out.append((day, session))
    return sorted(out, key=lambda item: item[0])


def _weeks(
    engine: Engine,
    data_dir: Any,
    plan: dict[str, Any],
    choice: Choice,
    today: date,
    lang: str,
    at: tuple[date, int] | None = None,
) -> list[dict[str, Any]]:
    """The plan's weeks with their sessions; ``at``: from this Monday on, the plan's weeks from
    this one (``ready_steps``)."""
    monday, first = at or (first_monday(plan, choice, today), 1)
    lead: list[dict[str, Any]] = []
    if choice.race is not None:
        earliest = _next_monday(today + timedelta(days=1))
        lead = lead_weeks(plan, (monday - earliest).days // 7)
        monday -= timedelta(weeks=len(lead))
    method = standing_agreements.athlete(engine, workout_method.load(engine), data_dir)
    method.lang = lang
    in_force = limits.active_rows(engine)
    out = []
    for n, week in enumerate([*lead, *plan["week"][first - 1 :]], start=1):
        start = monday + timedelta(weeks=n - 1)
        days = list(choice.days)
        if plan.get("steps"):
            days = list(apart(choice.days, plan["min_days"])) or days
        if choice.race is not None and start <= choice.race < start + timedelta(weeks=1):
            # The race week: nothing on the race day or after it.
            days = [d for d in days if d < choice.race.weekday()]
        sessions = []
        for weekday, spec in place(week["sessions"], days, choice.long_day):
            day = start + timedelta(days=weekday)
            try:
                done = workout_library.render(
                    spec["template"],
                    lang,
                    method,
                    on=day,
                    limits=limits.exercise_rules(in_force, day),
                    **spec["params"],
                )
            except workout_library.EmptiedByLimits:
                continue  # the athlete's limits leave nothing of it
            sessions.append(
                {
                    "date": day,
                    "role": spec["role"],
                    "name": done["name"],
                    "sport": done["type"],
                    "seconds": done["seconds"],
                    "description": done["text"],
                    "template": workout_rerender.stamp(done, method, lang),
                }
            )
        out.append(
            {
                "n": n,
                "monday": start,
                "phase": week["phase"],
                "kind": week["kind"],
                "seconds": sum(s["seconds"] for s in sessions),
                "sessions": sessions,
            }
        )
    return out


def _source_title(source: str, lang: str) -> str:
    """A source as a reader knows it: a knowledge-base article by its title, a study as it is."""
    try:
        seed = next((s for s in kb_seeds.load() if s.slug == source), None)
    except kb_seeds.SeedError:  # an install without the articles still shows its plans
        seed = None
    return kb_language.title(seed.body_md, lang, seed.title) if seed else source


def catalogue(
    engine: Engine, data_dir: Any, today: date, choice: Choice, lang: str
) -> list[dict[str, Any]]:
    """Every plan on offer with its hours a week and, when it does not fit, the reason."""
    out = []
    for plan in offered().values():
        # Hours as the plan is written: every session, on any days.
        full = Choice(days=tuple(range(7)), long_day=choice.long_day)
        weeks = _weeks(engine, data_dir, plan, full, today, lang)
        hours = [w["seconds"] / 3600 for w in weeks if w["kind"] == "load"]
        out.append(
            {
                **{k: plan[k] for k in ("id", "sport", "goal", "weeks", "min_days")},
                "sources": [_source_title(s, lang) for s in plan["sources"]],
                "method": plan["method"],
                "name": plan["name"][lang],
                "summary": plan["summary"][lang],
                "sessions_per_week": max(len(w["sessions"]) for w in plan["week"]),
                "steps": bool(plan.get("steps")),
                "hours_min": round(min(hours), 1),
                "hours_max": round(max(hours), 1),
                "reason": unfit(plan, choice, today),
            }
        )
    return out


def _calendar(engine: Engine, first: date, last: date, today: date) -> list[dict[str, Any]]:
    """The calendar items of a span that can be longer than one read of the calendar."""
    out: list[dict[str, Any]] = []
    while first <= last:
        until = min(last, first + timedelta(days=calendar_items.MAX_DAYS - 1))
        out += calendar_items.items(engine, first, until, today)
        first = until + timedelta(days=1)
    return out


def _notes(
    engine: Engine, today: date, choice: Choice, weeks: list[dict[str, Any]]
) -> list[list[dict[str, Any]]]:
    """Per week what clashes with it: a race or a calendar item on a session day, a limit in
    force. Information only, nothing is moved or blocked."""
    first = weeks[0]["monday"]
    last = weeks[-1]["monday"] + timedelta(days=6)
    found = [
        {"kind": "race", "name": r["name"], "date": str(r["date"])[:10]}
        for r in races.rows(engine, today, since=first, until=last)
        if choice.race is None or str(r["date"])[:10] != choice.race.isoformat()
    ]
    found += [
        {"kind": "event", "name": i["title"], "date": str(i["date"])[:10]}
        for i in _calendar(engine, first, last, today)
        if i["origin"] != "plan" and i["kind"] != races.RACE
    ]
    active = limits.active_rows(engine)
    out = []
    for week in weeks:
        session_days = {s["date"].isoformat() for s in week["sessions"]}
        week_days = {(week["monday"] + timedelta(days=d)).isoformat() for d in range(7)}
        notes = [
            n for n in found if n["date"] in (week_days if n["kind"] == "race" else session_days)
        ]
        for row in limits.on_day(active, week["monday"]):
            notes.append({"kind": "limit", "name": row["text"], "date": None})
        out.append(notes)
    return out


def _planned_after(engine: Engine, plan_id: str | None, today: date) -> list[Any]:
    if plan_id is None:
        return []
    with engine.connect() as conn:
        return list(
            conn.execute(
                select(
                    plan_session.c.id,
                    plan_session.c.date,
                    plan_session.c.workout,
                    plan_session.c.sport,
                ).where(
                    plan_session.c.plan_id == plan_id,
                    plan_session.c.status == "planned",
                    plan_session.c.date > today,
                )
            )
        )


def active(engine: Engine, today: date) -> bool:
    """Whether sessions ahead come from a ready-made plan: the season builder's automatic
    rebuild leaves such a plan alone."""
    rows = _planned_after(engine, plan_model.current_plan_id(engine), today)
    return any(str((r.workout or {}).get("origin", "")).startswith(ORIGIN) for r in rows)


def apply(
    engine: Engine,
    data_dir: Any,
    today: date,
    plan_key: str,
    choice: Choice,
    *,
    author: str,
    reason: str,
    lang: str = "nl",
    dry_run: bool = False,
    at: tuple[date, int] | None = None,
) -> dict[str, Any]:
    """Put a shipped plan in the calendar as one plan revision (``dry_run``: the preview).
    From week 1 on it replaces the sessions of the current plan; its undo brings them back.
    ``at``: a Monday and the plan's week to go on from there (``ready_steps``)."""
    plan = load().get(plan_key)
    if plan is None:
        raise ValueError(f"there is no ready-made plan {plan_key!r}")
    reason_why = unfit(plan, choice, today)
    if reason_why:
        raise Unfit(reason_why)
    weeks = _weeks(engine, data_dir, plan, choice, today, lang, at)
    first = weeks[0]["monday"]
    end = weeks[-1]["monday"] + timedelta(days=6)
    plan_id = plan_model.current_plan_id(engine)
    new_plan = None
    if plan_id is None:
        plan_id = f"ready-{plan['id']}"
        new_plan = {"name": plan["name"][lang], "start": first, "end": end}
    read_at = plan_model.version_now(engine, plan_id)
    origin = f"{ORIGIN}{plan['id']}@{plan['version']}"
    before = _planned_after(engine, None if new_plan else plan_id, today)
    # Calendar items stay as they are: a fixed moment's session and one an item points to.
    with engine.connect() as conn:
        items = conn.execute(select(calendar_item)).mappings()
        linked = calendar_items.linked_sessions([dict(r) for r in items if not r["deleted_at"]])
    replaced = [
        r
        for r in before
        if r.date >= first
        and r.id not in linked
        and ((r.workout or {}).get("template") or {}).get("id") != "fixed"
    ]
    own = 0
    if at:  # a step within the plan: the athlete's own training stays, but one run a day
        days = {s["date"] for w in weeks for s in w["sessions"]}
        ours = f"{ORIGIN}{plan['id']}@"
        made = [r for r in replaced if str((r.workout or {}).get("origin", "")).startswith(ours)]
        runs = [
            r for r in replaced if r not in made and r.date in days and family(r.sport) == "run"
        ]
        replaced, own = made + runs, len(runs)
    gone = [r.id for r in replaced]
    # What stays keeps its id, also when it was moved from the day the new plan wants.
    used = {r.id for r in before} - set(gone)
    sessions: list[dict[str, Any]] = []
    for week in weeks:
        for s in week["sessions"]:
            slot, k = s["sport"].lower(), 2
            while f"{plan_id}:{s['date'].isoformat()}:{slot}" in used:
                slot, k = f"{s['sport'].lower()}-{k}", k + 1
            sessions.append(
                {
                    **{k: s[k] for k in ("date", "name", "sport", "description", "template")},
                    "id": f"{plan_id}:{s['date'].isoformat()}:{slot}",
                    "slot": slot,
                    "layer": plan_model.SEASON,
                    "origin": origin,
                }
            )
    ids = {s["id"] for s in sessions}
    # A swim left out for want of a pool (#256) does not come back in the new plan.
    gone += plan_revision.left_out_ids(
        engine, None if new_plan else plan_id, max(first, today + timedelta(days=1))
    )
    sessions += [{"id": ident, "remove": True} for ident in gone if ident not in ids]
    week_rows = [
        {
            "monday": w["monday"],
            "phase": w["phase"],
            "kind": w["kind"],
            "hours": _hours(w["sessions"]),
            "note": None,
        }
        for w in weeks
    ]
    # Weeks of the replaced plan after this one ends have nothing planned any more.
    week_rows += [
        {"monday": monday, "phase": None, "kind": None, "hours": None, "note": None}
        for monday in _mondays_after(engine, None if new_plan else plan_id, end)
    ]
    notes = _notes(engine, today, choice, weeks)
    done = plan_revision.apply(
        engine,
        plan_id=plan_id,
        new_plan=new_plan,
        reason=reason,
        author=author,
        cause={
            "kind": "ready_plan",
            "plan": plan["id"],
            "version": plan["version"],
            # Where it stands, for a plan the athlete steps through week by week.
            **(
                {
                    "days": list(choice.days),
                    "long_day": choice.long_day,
                    "monday": first.isoformat(),
                    "week": at[1] if at else 1,
                }
                if plan.get("steps")
                else {}
            ),
        },
        today=today,
        horizon_end=end,
        weeks=week_rows,
        sessions=sessions,
        language=lang,
        dry_run=dry_run,
        read_at=read_at,
    )
    return {
        "plan": plan["id"],
        "revision": done["revision"],
        "start": first.isoformat(),
        "end": end.isoformat(),
        "replaces": len(replaced),
        "replaces_own": own,
        # The weeks at the plan's first level before its own week 1 (a race further away).
        "lead": 0 if at else len(weeks) - plan["weeks"],
        "weeks": [
            {
                "n": w["n"],
                "monday": w["monday"].isoformat(),
                "phase": w["phase"],
                "kind": w["kind"],
                "seconds": w["seconds"],
                "notes": found,
                "sessions": [
                    {
                        "date": s["date"].isoformat(),
                        "name": s["name"],
                        "sport": s["sport"],
                        "seconds": s["seconds"],
                    }
                    for s in w["sessions"]
                ],
            }
            for w, found in zip(weeks, notes, strict=True)
        ],
    }


def _mondays_after(engine: Engine, plan_id: str | None, end: date) -> list[date]:
    if plan_id is None:
        return []
    with engine.connect() as conn:
        return list(
            conn.execute(
                select(plan_week.c.monday).where(
                    plan_week.c.plan_id == plan_id, plan_week.c.monday > end
                )
            ).scalars()
        )


def _hours(sessions: list[dict[str, Any]]) -> dict[str, float]:
    out: dict[str, float] = {}
    for s in sessions:
        key = family(s["sport"]) or s["sport"].lower()
        out[key] = out.get(key, 0.0) + s["seconds"] / 3600
    return {k: round(v, 2) for k, v in out.items()}
