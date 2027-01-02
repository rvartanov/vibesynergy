"""Plan revisions: one rewrite of the season as one plan version (#229, phase 2).

A revision holds every week, target and session change of one rewrite in **one** plan
version, with each item's state before and after, the cause and a reason. It is applied at
once (the athlete's decision of 01-12-2026: no approval step for a revision) and then:

- the coach feed gets one "Plan change" entry with the per-week before and after, the cause
  and what the entry must say (``flags``); the alert check turns a new revision into a
  notification, "Schema herzien: …" (``alerts``);
- ``revert`` undoes the whole revision ("Herstellen") in one new plan version: every week,
  target and session it touched goes back to its state before, unless it changed again
  since (that item is kept and listed);
- the athlete can comment on it ("Commentaar geven", ``add_comment``); the AI coach reads
  the comments with the revision (``get``, ``latest``) on its next run.

``flags`` replaces a gate. The stability rule of the KB season method (``season_method``)
decides only whether the entry says "grote wijziging buiten de horizon"; a revision without a
clear cause (a race or event, an injury or another disruption, a settings change, a build)
still applies and says so; a chosen builder setting that did not fit is named with what was
done instead (``notes``). A revision never changes past days: a session on or before today,
or a week that has ended, is refused.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Engine, delete, func, insert, select, update

from vibesynergy import i18n
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import (
    change_entry,
    plan_guard,
    plan_lint,
    plan_model,
    season_method,
    strength_fill,
)
from vibesynergy.store.schema import (
    plan,
    plan_link,
    plan_revision,
    plan_session,
    plan_target,
    plan_version,
    plan_week,
)

APPLIED, REVERTED = "applied", "reverted"
# Causes that explain a revision; any other (or none) is flagged as no clear cause.
# ``comment``: the athlete's own comment on a revision, which the replan task follows (#229
# phase 3). ``moment``: an optional fixed moment that happens after all (#275). ``limit``: a
# limit the athlete added, changed or ended (#332).
CLEAR_CAUSES = frozenset(
    {
        "race",
        "event",
        "injury",
        "limit",
        "ready_plan",
        "disruption",
        "settings",
        "build",
        "comment",
        "trigger",
        "moment",
        "week_text",
        "week_note",
        "week_hours",
        "plan_review",
    }
)
WEEK_KEYS = ("phase", "kind", "hours", "hours_label", "note")
TARGET_KEYS = tuple(plan_model.TARGET_FIELDS)
SESSION_KEYS = (
    "date",
    "slot",
    "sport",
    "name",
    "duration_s",
    "distance_m",
    "workout",
    "description",
    "status",
)
# A revision whose fine-tuning a newer change interrupted (#267): the entry says so.
INTERRUPTED_TEXT = (
    "Onderbroken: een nieuwere wijziging ging voor, dus de AI-coach heeft deze herziening "
    "niet (helemaal) afgestemd. De volgende herziening gaat verder vanaf deze stand."
)
INTERRUPTED_TEXT_EN = (
    "Interrupted: a newer change came first, so the AI coach did not (fully) fine-tune this "
    "revision. The next revision continues from this state."
)
COMMENT_LIMIT = change_entry.COMMENT_LIMIT
REASON_LIMIT = 4000


# --- states as stored in a revision (JSON) ---------------------------------------------------


# In a session's ``workout`` (#256): the ``item`` it needs and the athlete cannot use, and what
# leaving it out took from its week's hours (``hours_s``) and sport target (``target_s``), in
# seconds, so its return gives back exactly that.
LEFT_OUT = "left_out"


def left_out_ids(engine: Engine, plan_id: str | None, first: date) -> list[str]:
    """The sessions from ``first`` that are out of the plan and may come back."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.id, plan_session.c.workout).where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == plan_model.SKIPPED,
                plan_session.c.date >= first,
            )
        )
        return [r.id for r in rows if (r.workout or {}).get(LEFT_OUT)]


def _session_state(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    out = {k: row[k] for k in SESSION_KEYS}
    out["date"] = row["date"].isoformat()
    return out


def _session_values(state: dict[str, Any]) -> dict[str, Any]:
    return {**state, "date": date.fromisoformat(state["date"])}


def _week_state(row: Any) -> dict[str, Any] | None:
    return None if row is None else {k: row[k] for k in WEEK_KEYS}


def _target_state(row: Any) -> dict[str, Any] | None:
    return None if row is None else {k: row[k] for k in TARGET_KEYS}


def overlay(
    week_rows: list[dict[str, Any]],
    session_rows: list[dict[str, Any]],
    changes: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The plan's week rows and planned session rows as they would be once ``changes`` (a
    revision's changes, ``apply(dry_run=True)``) are applied, in memory: nothing is written.
    Weeks sorted by number, sessions by day and id; only planned sessions are kept."""
    by = _overlay_shift(week_rows, changes)
    weeks = {int(r["n"]) + by: {**r, "n": int(r["n"]) + by} for r in week_rows}
    for item in changes.get("weeks") or []:
        n = int(item["week"])
        if item["after"] is None:
            weeks.pop(n, None)
            continue
        base = weeks.get(n) or {"n": n, "monday": date.fromisoformat(item["monday"])}
        weeks[n] = {**base, **item["after"]}
    sessions = {str(r["id"]): dict(r) for r in session_rows}
    for item in changes.get("sessions") or []:
        ident = str(item["id"])
        after = item["after"]
        if after is None or after.get("status") != "planned":
            sessions.pop(ident, None)
            continue
        sessions[ident] = {**sessions.get(ident, {}), "id": ident, **_session_values(after)}
    return (
        [weeks[n] for n in sorted(weeks)],
        sorted(sessions.values(), key=lambda r: (r["date"], r["id"])),
    )


def _overlay_shift(week_rows: list[dict[str, Any]], changes: dict[str, list]) -> int:
    """How many weeks earlier than the stored plan ``changes`` let it begin (``_earlier``):
    their week numbers count from there."""
    item = next(iter(changes.get("weeks") or []), None)
    if item is None or not week_rows:
        return 0
    row = week_rows[0]
    apart = (date.fromisoformat(item["monday"]) - row["monday"]).days // 7
    return int(item["week"]) - apart - int(row["n"])


# --- reading the plan ---------------------------------------------------------------------------


def _weeks(conn: Any, plan_id: str) -> dict[date, dict[str, Any]]:
    return {
        r["monday"]: dict(r)
        for r in conn.execute(select(plan_week).where(plan_week.c.plan_id == plan_id)).mappings()
    }


def _week_number(
    conn: Any, plan_id: str, monday: date, known: dict[date, dict], start: date | None = None
) -> int:
    """The plan's number for the week of ``monday`` (week 1 is the week of the plan's start;
    ``start``: the start of a plan that is not made yet)."""
    if monday in known:
        return known[monday]["n"]
    if known:
        anchor, row = next(iter(known.items()))
        n = row["n"] + (monday - anchor).days // 7
    else:
        start = start or conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
        if start is None:
            raise ValueError(f"plan {plan_id!r} has no start date to count weeks from")
        n = 1 + (monday - (start - timedelta(days=start.weekday()))).days // 7
    if n < 1:
        raise ValueError(f"the week of {monday.isoformat()} is before the plan's first week")
    return n


def _earlier(
    conn: Any,
    plan_id: str,
    mondays: Iterable[date],
    known: dict[date, dict[str, Any]],
) -> int:
    """How many weeks before the plan's first week the earliest of ``mondays`` is: a plan that
    begins later than what is written now begins earlier from then on, and its weeks count
    from there (``plan_model.begin_earlier``). 0 for a plan that is not made yet."""
    first = min(mondays, default=None)
    if first is None:
        return 0
    if known:
        anchor, row = next(iter(known.items()))
        begin = anchor - timedelta(weeks=row["n"] - 1)
    else:
        start = conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
        if start is None:
            return 0
        begin = _monday(start)
    return max(0, (begin - first).days // 7)


def _begin_earlier(conn: Any, plan_id: str, changes: dict[str, list[dict[str, Any]]]) -> int:
    """Move the plan's first week forward for ``changes`` (``_diff``), before they are
    written; returns by how many weeks."""
    mondays = [
        date.fromisoformat(i["monday"])
        for kind in ("weeks", "targets", "hours")
        for i in changes.get(kind) or []
    ]
    by = _earlier(conn, plan_id, mondays, _weeks(conn, plan_id))
    if by:
        plan_model.begin_earlier(conn, plan_id, by)
    return by


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


# --- applying ---------------------------------------------------------------------------------


def _prepare_sessions(
    engine: Engine, plan_id: str, sessions: list[dict[str, Any]]
) -> list[tuple[str, dict[str, Any] | None, dict[str, Any]]]:
    """(id, wanted row or None to take it out or put it back, the change) per session change;
    rows checked as every plan write checks them. ``left_out``: the item the athlete cannot
    use that keeps the session out of the plan (#256); the row says so, and ``put_back``
    brings it back as it was, or one a limit took out (``by_limit``). Taking one out without
    ``left_out`` ends that: it stays out.
    Nothing is written here, so the knowledge base is read once for all of them."""
    from vibesynergy.query import request_memo

    with request_memo.scope():
        return _prepared(engine, plan_id, sessions)


def _prepared(
    engine: Engine, plan_id: str, sessions: list[dict[str, Any]]
) -> list[tuple[str, dict[str, Any] | None, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any] | None, dict[str, Any]]] = []
    for item in sessions:
        if item.get("remove") or item.get("put_back"):
            if not item.get("id"):
                raise ValueError("a session to take out needs its id")
            out.append((str(item["id"]), None, item))
            continue
        ident, row = plan_model.session_row(
            engine,
            plan_id=plan_id,
            session_id=item.get("id"),
            day=item["date"],
            name=item.get("name") or "",
            sport=item.get("sport"),
            description=item.get("description") or "",
            slot=item.get("slot"),
            template=item.get("template"),
            layer=item.get("layer"),
            origin=item.get("origin"),
        )
        if item.get("left_out"):
            row["status"] = plan_model.SKIPPED
            row["workout"][LEFT_OUT] = item["left_out"]
        if item.get("agreed"):  # what gave way to a standing agreement, without a template
            row["workout"]["agreed"] = item["agreed"]
        out.append((ident, row, item))
    return out


# What a revision changes and counts. Its changes can also hold ``hours``: the hours fields of
# weeks where only the sessions change. Derived, so never counted, written or undone.
KINDS = ("weeks", "targets", "sessions")


def change_counts(changes: dict[str, Any] | None) -> dict[str, int]:
    """How many weeks, targets and sessions a revision changes."""
    return {k: len((changes or {}).get(k) or []) for k in KINDS}


def _recorded_details(conn: Any, plan_id: str) -> dict[str, dict[str, Any]]:
    """Per week (Monday) the hours fields the newest applied revision recorded for it."""
    out: dict[str, dict[str, Any]] = {}
    rows = conn.execute(
        select(plan_revision.c.changes)
        .where(plan_revision.c.plan_id == plan_id, plan_revision.c.status == APPLIED)
        .order_by(plan_revision.c.id.desc())
    ).scalars()
    for changes in rows:
        found = changes or {}
        for item in [*(found.get("weeks") or []), *(found.get("hours") or [])]:
            recorded = (item.get("hours_detail") or {}).get("after")
            if recorded:
                out.setdefault(item["monday"], recorded)
    return out


def _diff(
    engine: Engine,
    plan_id: str,
    *,
    weeks: list[dict[str, Any]],
    targets: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    today: date,
    start: date | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Every change with its state before and after; changes that change nothing left out.
    ``start``: the start of a plan that is not made yet (its week numbers)."""
    wanted_sessions = _prepare_sessions(engine, plan_id, sessions)
    out: dict[str, list[dict[str, Any]]] = {"weeks": [], "targets": [], "sessions": []}
    with engine.connect() as conn:
        known = _weeks(conn, plan_id)
        begins = (
            min(known, default=None)
            or conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
        )
        if begins:  # a target taken out before the plan begins takes nothing out
            targets = [
                i
                for i in targets
                if _monday(i["monday"]) >= _monday(begins)
                or any(i.get(k) is not None for k in TARGET_KEYS)
            ]
        by = _earlier(conn, plan_id, [_monday(i["monday"]) for i in (*weeks, *targets)], known)
        if by:  # the weeks as they count once the plan begins that much earlier
            known = {monday: {**row, "n": row["n"] + by} for monday, row in known.items()}
            if not known and start is None:
                start = min(_monday(i["monday"]) for i in (*weeks, *targets))
        week_changes: dict[date, dict[str, Any]] = {}
        gone = {_monday(item["monday"]) for item in weeks if item.get("remove")}
        detail: dict[date, dict[str, Any]] = {}
        recorded = (
            _recorded_details(conn, plan_id) if any(i.get("hours_detail") for i in weeks) else {}
        )
        for item in weeks:
            monday = _monday(item["monday"])
            if item.get("hours_detail"):
                detail[monday] = item["hours_detail"]
            fields = plan_model.week_fields(
                **{k: item[k] for k in ("phase", "kind", "hours", "note") if k in item}
            )
            week_changes.setdefault(monday, {}).update(fields)
        for monday, fields in sorted(week_changes.items()):
            if monday + timedelta(days=6) < today:
                raise ValueError(f"the week of {monday.isoformat()} has ended: never changed")
            row = known.get(monday)
            before = _week_state(row)
            after = {**(before or dict.fromkeys(WEEK_KEYS)), **fields}
            if monday in gone:
                after = None
            if after == before:
                continue
            n = _week_number(conn, plan_id, monday, known, start)
            found_week = {"week": n, "monday": monday.isoformat(), "before": before, "after": after}
            if detail.get(monday):
                # The week's hours as separate fields (#679 P04): as the builder derived
                # them now, and as the last revision that recorded them left them.
                found_week["hours_detail"] = {
                    "before": recorded.get(monday.isoformat()),
                    "after": detail[monday],
                }
            out["weeks"].append(found_week)
        target_rows = {
            (r["week"] + by, r["sport"]): r
            for r in conn.execute(
                select(plan_target).where(plan_target.c.plan_id == plan_id)
            ).mappings()
        }
        for item in targets:
            monday = _monday(item["monday"])
            if monday + timedelta(days=6) < today:
                raise ValueError(f"the week of {monday.isoformat()} has ended: never changed")
            sport = str(item.get("sport") or "").strip().lower()
            if not sport:
                raise ValueError("a target needs a sport")
            values = plan_model.target_values({k: item.get(k) for k in TARGET_KEYS})
            n = _week_number(conn, plan_id, monday, known, start)
            before = _target_state(target_rows.get((n, sport)))
            after = values if any(v is not None for v in values.values()) else None
            if after == before:
                continue
            out["targets"].append(
                {
                    "week": n,
                    "monday": monday.isoformat(),
                    "sport": sport,
                    "before": before,
                    "after": after,
                }
            )
        for ident, row, item in wanted_sessions:
            current = (
                conn.execute(
                    select(plan_session).where(
                        plan_session.c.plan_id == plan_id, plan_session.c.id == ident
                    )
                )
                .mappings()
                .first()
            )
            if (
                current is None
                and conn.execute(
                    select(plan_session.c.id).where(plan_session.c.id == ident)
                ).first()
            ):
                raise ValueError(f"session {ident!r} belongs to another plan")
            before = _session_state(current)
            if row is None:
                back = bool(item.get("put_back"))
                marked = bool(((before or {}).get("workout") or {}).get(LEFT_OUT))
                marked = marked or (back and bool(item.get("by_limit")))
                if before is None or not (
                    marked if back else before["status"] == "planned" or marked
                ):
                    continue  # nothing there to take out or to put back
                workout = {k: v for k, v in (before["workout"] or {}).items() if k != LEFT_OUT}
                if item.get("left_out"):
                    workout[LEFT_OUT] = item["left_out"]
                status = "planned" if back else plan_model.SKIPPED
                after = {**before, "status": status, "workout": workout}
            else:
                after = _session_state(row)
            days = [d for d in ((before or {}).get("date"), (after or {}).get("date")) if d]
            if any(date.fromisoformat(d) <= today for d in days):
                raise ValueError(f"session {ident!r} is on or before today: never changed")
            if after == before:
                continue
            out["sessions"].append({"id": ident, "before": before, "after": after})
        # A week whose own fields stay as they are can still hold other hours (#968).
        shown = {i["monday"] for i in out["weeks"]}
        touched = {
            _monday(date.fromisoformat(state["date"]))
            for item in out["sessions"]
            for state in (item["before"], item["after"])
            if state
        }
        only_hours: list[dict[str, Any]] = []
        for monday in sorted(touched & detail.keys()):
            was = recorded.get(monday.isoformat())
            if monday.isoformat() in shown or was == detail[monday]:
                continue
            only_hours.append(
                {
                    "week": _week_number(conn, plan_id, monday, known, start),
                    "monday": monday.isoformat(),
                    "hours_detail": {"before": was, "after": detail[monday]},
                }
            )
        if only_hours:
            out["hours"] = only_hours
    return out


def _beyond(changes: dict[str, list[dict[str, Any]]], horizon_end: date) -> dict[str, Any]:
    """What the revision changes beyond the plan horizon (a week counts when its Monday is)."""
    weeks: set[int] = set()
    shares: list[float] = []
    for item in changes["weeks"]:
        if date.fromisoformat(item["monday"]) > horizon_end:
            weeks.add(item["week"])
            before = sum(((item["before"] or {}).get("hours") or {}).values())
            after = sum(((item["after"] or {}).get("hours") or {}).values())
            if before:
                shares.append(abs(after - before) / before)
            elif after:
                shares.append(1.0)
    for item in changes["targets"]:
        if date.fromisoformat(item["monday"]) > horizon_end:
            weeks.add(item["week"])
    sessions = 0
    days_hit: set[str] = set()
    for item in changes["sessions"]:
        days = [s["date"] for s in (item["before"], item["after"]) if s]
        if any(date.fromisoformat(d) > horizon_end for d in days):
            sessions += 1
            days_hit.update(d for d in days if date.fromisoformat(d) > horizon_end)
    # Weeks, sessions and days are counted apart (#679 P05): one day can hold several changed
    # sessions, and a moved session touches two days.
    return {
        "weeks": len(weeks),
        "hours_share": max(shares, default=0.0),
        "sessions": sessions,
        "days": len(days_hit),
    }


def flags(
    engine: Engine,
    changes: dict[str, list[dict[str, Any]]],
    *,
    cause: dict[str, Any],
    horizon_end: date,
    notes: list[dict[str, Any]] | None = None,
    plan_id: str | None = None,
) -> list[dict[str, Any]]:
    """What the revision's entry must say. Never a gate: the revision applies either way.

    - ``week_note_stale`` (#733): weeks whose hours or sessions this revision changes while
      their note stays as it was; the note describes a week that no longer exists. The replan
      run is asked to rewrite those notes, and until it has, the plan check
      ``week.note_matches`` shows them as outdated.

    - ``large_beyond_horizon``: the changes beyond the horizon exceed the KB stability rule
      (``season_method``). Without the rule, every change beyond the horizon is large.
    - ``no_clear_cause``: no race or event, injury, disruption, settings change or build.
    - ``setting``: a chosen builder setting that did not fit, with what was done instead.
    - ``hours_cap``: agreed weeks the athlete's hours setting could not reach (#731): one
      flag naming them, so the athlete keeps them or has them changed.
    - ``mobility``: mobility values (#126) the athlete did not choose, from the workout
      method, named so they can be changed; ``core`` the same for core and stability (#250);
      ``kb_rule_missing``: a KB rule that is missing.
    """
    out: list[dict[str, Any]] = []
    beyond = _beyond(changes, horizon_end)
    if beyond["weeks"] or beyond["sessions"]:
        method = season_method.load(engine)
        rule = season_method.stability(method)
        if rule is None:
            large = True
        else:

            def limit(key: str) -> float:
                return season_method.number(method, "stability", key) or 0.0

            large = (
                beyond["weeks"] > limit("max_weeks")
                or beyond["hours_share"] > limit("max_hours_share")
                or beyond["sessions"] > limit("max_sessions")
            )
        if large:
            out.append(
                {
                    "kind": "large_beyond_horizon",
                    **beyond,
                    "rule": rule is not None,
                    "method_version": method.get("_version"),
                }
            )
    if (cause or {}).get("kind") not in CLEAR_CAUSES:
        out.append({"kind": "no_clear_cause"})
    stale = stale_notes(engine, changes, plan_id)
    if stale:
        out.append({"kind": "week_note_stale", "weeks": stale})
    for note in notes or []:
        flag = {"kind": "setting", **note}
        if flag["kind"] == "setting" and not flag.get("text"):
            flag["text"] = setting_text(flag)
        out.append(flag)
    return out


def stale_notes(
    engine: Engine, changes: dict[str, list[dict[str, Any]]], plan_id: str | None = None
) -> list[str]:
    """The Mondays of weeks that have a note and whose hours or sessions the changes alter
    while the changes leave the note itself as it was (#733)."""
    touched: set[str] = set()
    notes: dict[str, str] = {}
    for item in changes["weeks"]:
        before, after = item["before"], item["after"]
        if before is None or after is None:
            continue
        notes[item["monday"]] = (after.get("note") or "").strip()
        if (before.get("note") or "").strip() != notes[item["monday"]]:
            continue  # the revision rewrote the note itself
        if before.get("hours") != after.get("hours"):
            touched.add(item["monday"])
    for item in changes["sessions"]:
        # A session moved to another week changes both: the week it left too.
        for state in (item["before"], item["after"]):
            if not state or not state.get("date"):
                continue
            touched.add(_monday(date.fromisoformat(str(state["date"])[:10])).isoformat())
    plan_id = plan_id or plan_model.current_plan_id(engine)
    if not touched or not plan_id:
        return []
    with engine.connect() as conn:
        known = {m.isoformat(): r for m, r in _weeks(conn, plan_id).items()}
    rewritten = {
        item["monday"]
        for item in changes["weeks"]
        if item["before"]
        and (item["before"].get("note") or "") != (item["after"] or {}).get("note")
    }

    def note_of(monday: str) -> str:
        if monday in notes:
            return notes[monday]
        return str((known.get(monday) or {}).get("note") or "").strip()

    return sorted(m for m in touched if m not in rewritten and note_of(m))


def note_state(engine: Engine, plan_id: str | None = None) -> dict[str, tuple[Any, ...]]:
    """Per Monday of a week with a note: the note, the hours and the planned sessions (their
    day, name, sport and text), for ``stale_between`` (#788)."""
    plan_id = plan_id or plan_model.current_plan_id(engine)
    if not plan_id:
        return {}
    with engine.connect() as conn:
        weeks = _weeks(conn, plan_id)
        rows = conn.execute(
            select(
                plan_session.c.date,
                plan_session.c.name,
                plan_session.c.sport,
                plan_session.c.description,
            )
            .where(plan_session.c.plan_id == plan_id, plan_session.c.status == "planned")
            .order_by(plan_session.c.date, plan_session.c.id)
        ).all()
    sessions: dict[str, list[tuple[Any, ...]]] = {}
    for day, name, sport, text in rows:
        week = sessions.setdefault(_monday(day).isoformat(), [])
        week.append((day.isoformat(), name, sport, text))
    return {
        m.isoformat(): (
            str(w.get("note") or "").strip(),
            w.get("hours"),
            tuple(sessions.get(m.isoformat(), ())),
        )
        for m, w in weeks.items()
        if str(w.get("note") or "").strip() or m.isoformat() in sessions
    }


def stale_between(
    before: dict[str, tuple[Any, ...]], after: dict[str, tuple[Any, ...]]
) -> list[str]:
    """The Mondays of weeks that have a note whose hours or sessions changed from ``before``
    to ``after`` while the note stayed as it was (#788): any change to the plan counts, a
    hand edit, a fine-tuning step or a revert as much as a rebuild."""
    out = []
    for monday, (note, hours, sessions) in after.items():
        old = before.get(monday)
        if not note or old is None or old[0] != note:
            continue
        if old[1] != hours or old[2] != sessions:
            out.append(monday)
    return sorted(out)


def setting_text(flag: dict[str, Any]) -> str:
    """What a chosen setting that did not fit says in the entry (the plan's language), so the
    athlete sees the setting and what was done instead (#229: settings are hard input)."""
    if flag.get("setting") == "taper_weeks":
        race = f" vóór {flag['race']}" if flag.get("race") else ""
        return (
            f"Je gekozen afbouw van {flag.get('chosen')} weken paste niet{race}: "
            f"{flag.get('used')} weken in de plaats."
        )
    setting = flag.get("setting") or "een instelling"
    return (
        f"Je gekozen instelling {setting} ({flag.get('chosen')}) paste niet: "
        f"{flag.get('used')} in de plaats."
    )


def week_summary(changes: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Per week, what changed: phase, kind and hours before and after, targets, and the
    sessions added, changed, moved or taken out (the entry's per-week before and after)."""
    by_week: dict[str, dict[str, Any]] = {}

    def week(monday: str) -> dict[str, Any]:
        return by_week.setdefault(
            monday,
            {
                "monday": monday,
                "week": None,
                "hours_detail": None,
                "before": None,
                "after": None,
                "targets": [],
                "added": [],
                "changed": [],
                "moved": [],
                "removed": [],
            },
        )

    for item in changes["weeks"]:
        found = week(item["monday"])
        found["week"] = item["week"]
        pick = ("phase", "kind", "hours", "hours_label")
        found["hours_detail"] = item.get("hours_detail")
        found["before"] = item["before"] and {k: item["before"].get(k) for k in pick}
        found["after"] = item["after"] and {k: item["after"].get(k) for k in pick}
    for item in changes["targets"]:
        found = week(item["monday"])
        found["week"] = found["week"] or item["week"]
        found["targets"].append(
            {"sport": item["sport"], "before": item["before"], "after": item["after"]}
        )
    for item in changes["sessions"]:
        before: dict[str, Any] = item["before"] or {}
        after: dict[str, Any] = item["after"] or {}
        was, now = before.get("status") == "planned", after.get("status") == "planned"
        line = {"id": item["id"], "name": after.get("name") or before.get("name")}
        if not (was or now):
            continue
        day = after["date"] if now else before["date"]
        bucket = week(_monday(date.fromisoformat(day)).isoformat())
        line["date"] = day
        if now and not was:
            bucket["added"].append(line)
        elif was and not now:
            bucket["removed"].append(line)
        elif before["date"] != after["date"]:
            bucket["moved"].append({**line, "from": before["date"]})
        else:
            bucket["changed"].append(line)
    # Beside what else is shown of the week; alone (a session moved out of it) they say nothing.
    for item in changes.get("hours") or []:
        found = by_week.get(item["monday"])
        if found is not None:
            found["week"] = item["week"]
            found["hours_detail"] = item["hours_detail"]
    return [by_week[k] for k in sorted(by_week)]


def _write_week(conn: Any, plan_id: str, item: dict[str, Any], state: Any, n: int) -> None:
    where = (plan_week.c.plan_id == plan_id, plan_week.c.n == item["week"])
    if state is None:
        conn.execute(delete(plan_week).where(*where))
        return
    exists = conn.execute(select(plan_week.c.n).where(*where)).first()
    if exists:
        conn.execute(update(plan_week).where(*where).values(version=n, **state))
    else:
        conn.execute(
            insert(plan_week).values(
                plan_id=plan_id,
                n=item["week"],
                monday=date.fromisoformat(item["monday"]),
                version=n,
                **state,
            )
        )


def _write_target(conn: Any, plan_id: str, item: dict[str, Any], state: Any, n: int) -> None:
    conn.execute(
        delete(plan_target).where(
            plan_target.c.plan_id == plan_id,
            plan_target.c.week == item["week"],
            plan_target.c.sport == item["sport"],
        )
    )
    if state is not None:
        conn.execute(
            insert(plan_target).values(
                plan_id=plan_id, week=item["week"], sport=item["sport"], version=n, **state
            )
        )


def _write_session(conn: Any, plan_id: str, ident: str, state: Any, n: int) -> None:
    exists = conn.execute(select(plan_session.c.id).where(plan_session.c.id == ident)).first()
    if state is None:
        # An added session undone: gone, or out of the plan when intervals.icu has a copy
        # (the mirror then removes that copy).
        linked = conn.execute(
            select(plan_link.c.session_id).where(plan_link.c.session_id == ident)
        ).first()
        if linked:
            conn.execute(
                update(plan_session)
                .where(plan_session.c.id == ident)
                .values(status=plan_model.SKIPPED, version=n)
            )
        else:
            conn.execute(delete(plan_session).where(plan_session.c.id == ident))
        return
    values = _session_values(state)
    if exists:
        conn.execute(
            update(plan_session).where(plan_session.c.id == ident).values(version=n, **values)
        )
    else:
        conn.execute(insert(plan_session).values(id=ident, plan_id=plan_id, version=n, **values))


def _ensure_plan_end(conn: Any, plan_id: str, changes: dict[str, list]) -> None:
    """A season longer than the plan moves the plan's last day along; a plan that loses its last
    weeks ends with what is left of it."""
    ends = {
        gone: [
            date.fromisoformat(w["monday"]) + timedelta(days=6)
            for w in changes["weeks"]
            if (w["after"] is None) is gone
        ]
        for gone in (True, False)
    }
    end = conn.execute(select(plan.c.end).where(plan.c.id == plan_id)).scalar()
    if ends[True] and end == max(ends[True]):
        week = conn.execute(
            select(func.max(plan_week.c.monday)).where(plan_week.c.plan_id == plan_id)
        ).scalar()
        day = conn.execute(
            select(func.max(plan_session.c.date)).where(
                plan_session.c.plan_id == plan_id, plan_session.c.status == "planned"
            )
        ).scalar()
        left = [d for d in (week and week + timedelta(days=6), day) if d]
        if left and max(left) < end:
            end = max(left)
            conn.execute(update(plan).where(plan.c.id == plan_id).values(end=end))
    days = ends[False]
    days += [
        date.fromisoformat(s["after"]["date"])
        for s in changes["sessions"]
        if s["after"] and s["after"]["status"] == "planned"
    ]
    if not days:
        return
    if end is None or max(days) > end:
        conn.execute(update(plan).where(plan.c.id == plan_id).values(end=max(days)))


def _entry_text(reason: str, found: list[dict[str, Any]], language: str = "nl") -> str:
    """The feed entry's text: the reason, then what it must say, in ``language`` (#273: the
    athlete's; Dutch, the stored text, unless English is asked for)."""
    from vibesynergy.query import plan_texts

    en = language == "en"
    lines = [reason.strip()]
    for flag in found:
        if flag["kind"] == "large_beyond_horizon":
            lines.append(
                "Large change beyond the horizon." if en else "Grote wijziging buiten de horizon."
            )
        elif flag["kind"] == "no_clear_cause":
            lines.append("No clear cause." if en else "Zonder duidelijke aanleiding.")
        elif flag["kind"] == "setting":
            lines.append(str(plan_texts.text(flag, language) or setting_text(flag)))
        elif flag["kind"] == "interrupted":
            lines.append(INTERRUPTED_TEXT_EN if en else INTERRUPTED_TEXT)
        elif flag["kind"] == "kb_rule_missing" and flag.get("text"):
            # a rule of another method (mobility, #126)
            lines.append(str(plan_texts.text(flag, language)))
        elif flag["kind"] == "kb_rule_missing" and flag.get("rule"):
            lines.append(
                f"Rule missing in the season method: {flag['rule']}."
                if en
                else f"Regel ontbreekt in de seizoensmethode: {flag['rule']}."
            )
        elif flag["kind"] in (
            "mobility",
            "core",
            "recent",
            "method",
            "block",
            "block_plan",
            "hours_cap",
            "beyond_window",
            "equipment",
            "coach_gone",
        ) and flag.get("text"):
            # The mobility or core values from the method, so the athlete can change them
            # (#126, #250); the starting point of a build on recent training (#251); a race
            # block in another sport and one that does not fit (#254); swims left out for want
            # of a pool (#256).
            lines.append(str(plan_texts.text(flag, language)))
        elif plan_texts.shown(flag):
            lines.append(str(plan_texts.text(flag, language)))
    return "\n".join(lines)[:REASON_LIMIT]


def apply(
    engine: Engine,
    *,
    reason: str,
    author: str,
    cause: dict[str, Any] | None,
    today: date,
    horizon_end: date,
    weeks: list[dict[str, Any]] | None = None,
    targets: list[dict[str, Any]] | None = None,
    sessions: list[dict[str, Any]] | None = None,
    notes: list[dict[str, Any]] | None = None,
    plan_id: str | None = None,
    dry_run: bool = False,
    new_plan: dict[str, Any] | None = None,
    within: Callable[[Any, int], None] | None = None,
    language: str = "nl",
    own: bool = False,
    read_at: int | None = None,
    limit: bool = False,
) -> dict[str, Any]:
    """Apply one revision at once, in one plan version.

    ``own``: the AI coach's own changes with its reason, as in ``amend``.

    ``new_plan``: ``{"name", "start", "end"}`` of a first plan (id ``plan_id``) that is
    made in the same transaction (a concept built from nothing). ``within(conn,
    revision_id)``: more writes that belong to this revision, done in its transaction
    (raise to undo it all).

    ``weeks``: ``{"monday", "phase"?, "kind"?, "hours"?, "note"?}`` (only the fields given
    change). ``targets``: ``{"monday", "sport", "time_s", "distance_m", "load"}`` (no values
    takes the target out). ``sessions``: ``{"id"?, "date", "name", "sport", "description",
    "slot"?, "template"?, "layer"?}``, or ``{"id", "remove": True}`` to take one out
    (``_prepare_sessions`` for ``left_out`` and ``put_back``).
    The changes are checked first (``plan_guard``, a ``ValueError``; a dry run gives what it
    found as ``faults``), and they are not written over a plan that changed since they were
    worked out (``plan_model.PlanMoved``): ``read_at`` is the plan's version when the caller
    began to read it. ``limit``: these are the sessions a limit of the athlete changes, which
    holds at once, so they are not checked.

    ``cause``: ``{"kind": "race" | "event" | "injury" | "disruption" | "settings" |
    "build" | …, "text"?, …}``. ``notes``: chosen settings that did not fit, each
    ``{"setting", "text"}``. Without any change nothing is written (``revision`` None)."""
    from vibesynergy.query import coach_changes

    plan_id = plan_id or plan_model.current_plan_id(engine)
    if not plan_id:
        raise ValueError("there is no plan yet: create one with `vibesynergy plan create`")
    if not (reason or "").strip():
        raise ValueError("a reason is required")
    cause = dict(cause or {})
    if new_plan is not None:
        read_at = None  # there is no plan yet to have moved
    elif read_at is None:
        read_at = plan_model.version_now(engine, plan_id)
    changes = _diff(
        engine,
        plan_id,
        weeks=weeks or [],
        targets=targets or [],
        sessions=sessions or [],
        today=today,
        start=(new_plan or {}).get("start"),
    )
    found = flags(
        engine, changes, cause=cause, horizon_end=horizon_end, notes=notes, plan_id=plan_id
    )
    counts = change_counts(changes)
    summary = week_summary(changes)
    out: dict[str, Any] = {
        "revision": None,
        "version": None,
        "counts": counts,
        "flags": found,
        "weeks": summary,
        "changes": changes,
        "dry_run": dry_run,
    }
    if dry_run or not any(counts.values()):
        if dry_run:
            with engine.connect() as conn:
                out["faults"] = plan_guard.check(engine, conn, plan_id, changes)
        return out
    now = utc_now()
    with engine.begin() as conn:
        plan_model.hold(conn, plan_id, read_at)
        if new_plan is not None and conn.execute(select(plan.c.id)).first() is not None:
            raise plan_model.PlanMoved("a plan was made in the meantime: nothing was changed")
        if not limit:
            plan_guard.refuse(engine, conn, plan_id, changes)
        if new_plan is not None:
            plan_model.insert_plan(
                conn,
                ident=plan_id,
                name=new_plan["name"],
                start=new_plan["start"],
                end=new_plan["end"],
                reason=reason,
                author=author,
            )
        else:
            _begin_earlier(conn, plan_id, changes)
        n = plan_model._bump(  # pyright: ignore[reportPrivateUsage]
            conn, plan_id, author=author, reason=reason, summary={"revision": counts}
        )
        ident = conn.execute(
            insert(plan_revision)
            .values(
                plan_id=plan_id,
                created_at=now,
                author=author,
                reason=reason.strip()[:REASON_LIMIT],
                cause={**cause, "own": coach_changes.record(changes)} if own else cause,
                status=APPLIED,
                version=n,
                changes=changes,
                flags=found,
            )
            .returning(plan_revision.c.id)
        ).scalar_one()
        conn.execute(
            update(plan_version)
            .where(plan_version.c.plan_id == plan_id, plan_version.c.n == n)
            .values(summary={"revision": ident, **counts})
        )
        for item in changes["weeks"]:
            _write_week(conn, plan_id, item, item["after"], n)
        for item in changes["targets"]:
            _write_target(conn, plan_id, item, item["after"], n)
        for item in changes["sessions"]:
            _write_session(conn, plan_id, item["id"], item["after"], n)
        _ensure_plan_end(conn, plan_id, changes)
        first = min((date.fromisoformat(w["monday"]) for w in summary), default=None)
        plan_model._feed_change(  # pyright: ignore[reportPrivateUsage]
            conn,
            author=author,
            reason=_entry_text(reason, found, language),
            day=first,
            version=n,
            change={
                "action": "revision",
                "revision": ident,
                "cause": _public(cause),
                "flags": found,
                "weeks": summary,
                "counts": counts,
            },
        )
        if within is not None:
            within(conn, ident)
    out.update(revision=ident, version=n)
    return out


# --- reading, undo and comments ------------------------------------------------------------------


# Kept in a stored cause for the undo and the plan builder only; no reader gets them.
HIDDEN = frozenset({"own", "choice", "builder"})


def _public(cause: dict[str, Any] | None) -> dict[str, Any]:
    """A revision's cause as every reader gets it."""
    return {k: v for k, v in (cause or {}).items() if k not in HIDDEN}


def _row(conn: Any, row: Any, *, full: bool, today: date | None = None) -> dict[str, Any]:
    data = dict(row)
    data["undo"] = undo_check(conn, row, today or utc_now().date())
    for key in ("created_at", "reverted_at"):
        data[key] = data[key].isoformat() if data.get(key) else None
    data["weeks"] = week_summary(data["changes"])
    data["counts"] = change_counts(data["changes"])
    if data.get("tuning"):
        data["tuning"] = _said(data["tuning"])
    data["cause"] = _public(data.get("cause"))
    if not full:
        data.pop("changes")
    data["comments"] = [
        _comment(c) for c in change_entry.comments_of(conn, change_entry.PLAN_REVISION, data["id"])
    ]
    return data


def _comment(item: dict[str, Any]) -> dict[str, Any]:
    """A comment as the plan revision tools give it (``revision_id``, as before #236)."""
    return {**item, "revision_id": item["subject_id"]}


def revision_link(revision_id: int) -> str:
    """The revision on Build a plan (#229 phase 4, #247): its row open, with its weeks' diff."""
    return f"#/planning/builder?revision={int(revision_id)}"


def entry(revision: dict[str, Any]) -> dict[str, Any]:
    """A revision (``get``/``latest``) in the shared entry shape (``change_entry``)."""
    undo = {"available": revision["status"] == APPLIED}
    if not undo["available"]:
        undo["why"] = revision["status"]
    return change_entry.shape(
        change_entry.PLAN_REVISION,
        ident=revision["id"],
        title=str(revision.get("reason") or "").split("\n")[0][:300],
        at=revision.get("created_at"),
        author=revision.get("author") or "",
        status=revision["status"],
        reason=revision.get("reason") or "",
        cause={**(revision.get("cause") or {}), "flags": revision.get("flags") or []},
        diff={"kind": "weeks", "weeks": revision.get("weeks") or []},
        undo=revision.get("undo", undo),
        comments=revision.get("comments") or [],
        link=revision_link(revision["id"]),
    )


def get(
    engine: Engine, revision_id: int, *, full: bool = True, today: date | None = None
) -> dict[str, Any]:
    """One revision: cause, reason, flags, per-week summary, every change and comments."""
    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_revision).where(plan_revision.c.id == int(revision_id)))
            .mappings()
            .first()
        )
        if row is None:
            raise LookupError(f"no plan revision {revision_id}")
        return _row(conn, row, full=full, today=today)


def is_applied(engine: Engine, revision_id: int) -> bool:
    """Whether the revision stands: applied, and not undone since."""
    with engine.connect() as conn:
        query = select(plan_revision.c.status).where(plan_revision.c.id == int(revision_id))
        return conn.execute(query).scalar() == APPLIED


def latest(
    engine: Engine, limit: int = 10, plan_id: str | None = None, *, today: date | None = None
) -> list[dict[str, Any]]:
    """The newest revisions of the plan, newest first, with per-week summary and comments
    (without every item's full before and after: ``get`` has those)."""
    plan_id = plan_id or plan_model.current_plan_id(engine)
    if not plan_id:
        return []
    with engine.connect() as conn:
        rows = list(
            conn.execute(
                select(plan_revision)
                .where(plan_revision.c.plan_id == plan_id)
                .order_by(plan_revision.c.id.desc())
                .limit(max(1, min(int(limit), 50)))
            ).mappings()
        )
        return [_row(conn, r, full=False, today=today) for r in rows]


def _current(conn: Any, plan_id: str, kind: str, item: dict[str, Any]) -> Any:
    if kind == "weeks":
        row = (
            conn.execute(
                select(plan_week).where(
                    plan_week.c.plan_id == plan_id, plan_week.c.n == item["week"]
                )
            )
            .mappings()
            .first()
        )
        return _week_state(row)
    if kind == "targets":
        row = (
            conn.execute(
                select(plan_target).where(
                    plan_target.c.plan_id == plan_id,
                    plan_target.c.week == item["week"],
                    plan_target.c.sport == item["sport"],
                )
            )
            .mappings()
            .first()
        )
        return _target_state(row)
    row = (
        conn.execute(select(plan_session).where(plan_session.c.id == item["id"])).mappings().first()
    )
    return _session_state(row)


def _kept_reason(
    conn: Any, plan_id: str, kind: str, item: dict[str, Any], today: date
) -> str | None:
    """The same eligibility for the revision log and the actual undo."""
    now, after = _current(conn, plan_id, kind, item), item["after"]
    if kind == "sessions" and now and after:  # a filled weight worked out again is no change (#963)
        now, after = (
            {
                **state,
                "workout": strength_fill.written(state["workout"]),
                # Nor is a length that follows the time it really took (#1111).
                **(
                    {"name": plan_lint.restated(state["name"] or "", 0), "duration_s": None}
                    if (state["workout"] or {}).get("garmin_block")
                    else {}
                ),
            }
            for state in (now, after)
        )
    if now != after:
        return "changed since"
    if kind == "weeks" and date.fromisoformat(item["monday"]) + timedelta(6) < today:
        return "past"
    if kind == "sessions":
        days = [s["date"] for s in (item["before"], item["after"]) if s]
        if any(date.fromisoformat(d) <= today for d in days):
            return "past"
    return None


Place = tuple[str, str, Any]  # a combined workout: day, group and time of day


def _places(item: dict[str, Any]) -> set[Place]:
    """The combined workouts a changed session is or was a part of."""
    return {
        place
        for state in (item["before"], item["after"])
        if state and (place := plan_guard.place(state)) is not None
    }


def _is_held(item: dict[str, Any], held: set[Place]) -> bool:
    """Whether a changed session is or was a part of one of these combined workouts."""
    from vibesynergy.query import brick_pairs

    return any(
        a[:2] == b[:2] and brick_pairs.same_time(a[2], b[2]) for a in _places(item) for b in held
    )


def _back(item: dict[str, Any]) -> dict[str, Any]:
    return {**item, "before": item["after"], "after": item["before"]}


def _held_groups(conn: Any, revision: Any, today: date) -> set[Place]:
    """The combined workouts an undo has to leave as they are, so that it never leaves half of
    one: with a part that cannot go back, or with one that came or changed after this
    revision and would stay behind alone."""
    plan_id = revision["plan_id"]
    items = [i for i in revision["changes"]["sessions"] if _places(i)]
    kept = {i["id"] for i in items if _kept_reason(conn, plan_id, "sessions", i, today)}
    held = {group for i in items if i["id"] in kept for group in _places(i)}
    # What this revision or its fine-tuning wrote is in its changes; any other session with a
    # newer version came or changed since, also when it was fine-tuned elsewhere after that.
    mine = {str(i["id"]) for i in revision["changes"]["sessions"]}
    while True:
        # A session that stays keeps both its days: where it is and where it came from.
        while more := {g for i in items if _is_held(i, held) for g in _places(i)} - held:
            held |= more
        back = {"sessions": [_back(i) for i in items if not _is_held(i, held)]}
        rows = plan_guard.rows_on(conn, plan_id, plan_guard.days_of(back))
        later = {
            str(r["id"])
            for r in rows
            if r["version"] > revision["version"] and str(r["id"]) not in mine
        }
        then = plan_guard.after_changes(rows, back)
        left = plan_guard.half_groups(rows, then, {str(i["id"]) for i in back["sessions"]})
        alone = {ident for f in left for ident in f["sessions"]} & later
        more = {p for r in then if str(r["id"]) in alone and (p := plan_guard.place(r))} - held
        if not more:
            return held
        held |= more


def undo_check(conn: Any, revision: Any, today: date) -> dict[str, Any]:
    """Whether any part of this revision can still be undone."""
    if revision["status"] != APPLIED:
        return {"available": False, "why": revision["status"]}
    grouped = []
    for kind in ("weeks", "targets", "sessions"):
        for item in revision["changes"][kind]:
            if kind == "sessions" and _places(item):
                grouped.append(item)
            elif _kept_reason(conn, revision["plan_id"], kind, item, today) is None:
                return {"available": True}
    if grouped:
        held = _held_groups(conn, revision, today)
        if any(not _is_held(item, held) for item in grouped):
            return {"available": True}
    return {"available": False, "why": "past_or_changed"}


def revert(
    engine: Engine,
    revision_id: int,
    *,
    author: str,
    today: date,
    reason: str | None = None,
    language: str = "nl",
) -> dict[str, Any]:
    """Undo a whole revision ("Herstellen") in one new plan version: each week, target and
    session it touched goes back to its state before. An item changed again since, or a
    session that is now on or before today, is kept as it is and listed in ``kept``. The
    limit changes that caused it go back too (``limits.undo_revision``)."""
    with engine.connect() as conn:
        row = (
            conn.execute(select(plan_revision).where(plan_revision.c.id == int(revision_id)))
            .mappings()
            .first()
        )
    if row is None:
        raise LookupError(f"no plan revision {revision_id}")
    if row["status"] != APPLIED:
        raise ValueError(f"plan revision {revision_id} is {row['status']}: nothing to undo")
    plan_id = row["plan_id"]
    why = (reason or "").strip() or i18n.translator(language)(
        "Plan revision {n} undone", n=revision_id
    )
    now = utc_now()
    restored: dict[str, list[dict[str, Any]]] = {"weeks": [], "targets": [], "sessions": []}
    kept: list[dict[str, Any]] = []
    with engine.begin() as conn:
        plan_model.hold(conn, plan_id)
        row = (
            conn.execute(select(plan_revision).where(plan_revision.c.id == int(revision_id)))
            .mappings()
            .one()
        )
        if row["status"] != APPLIED:
            raise ValueError(f"plan revision {revision_id} is {row['status']}: nothing to undo")
        changes = row["changes"]  # as it is now: it may have been fine-tuned meanwhile
        held = _held_groups(conn, row, today)
        for kind in ("weeks", "targets", "sessions"):
            for item in changes[kind]:
                kept_reason = _kept_reason(conn, plan_id, kind, item, today)
                if kept_reason is None and kind == "sessions" and _is_held(item, held):
                    kept_reason = "part of a combined workout that changed since"
                if kept_reason:
                    kept.append({"kind": kind, **_label(kind, item), "why": kept_reason})
                    continue
                restored[kind].append(_back(item))
        counts = {k: len(v) for k, v in restored.items()}
        if not any(counts.values()):
            raise ValueError(
                f"nothing of plan revision {revision_id} can be undone: it all changed since "
                "or is in the past"
            )
        n = plan_model._bump(  # pyright: ignore[reportPrivateUsage]
            conn,
            plan_id,
            author=author,
            reason=why,
            summary={"revert": int(revision_id), **counts},
        )
        for item in restored["weeks"]:
            _write_week(conn, plan_id, item, item["after"], n)
        for item in restored["targets"]:
            _write_target(conn, plan_id, item, item["after"], n)
        for item in restored["sessions"]:
            _write_session(conn, plan_id, item["id"], item["after"], n)
        _give_back(conn, plan_id, restored, n)
        _ensure_plan_end(conn, plan_id, restored)
        conn.execute(
            update(plan_revision)
            .where(plan_revision.c.id == int(revision_id))
            .values(status=REVERTED, reverted_at=now, reverted_version=n)
        )
        summary = week_summary(restored)
        first = min((date.fromisoformat(w["monday"]) for w in summary), default=None)
        plan_model._feed_change(  # pyright: ignore[reportPrivateUsage]
            conn,
            author=author,
            reason=why,
            day=first,
            version=n,
            change={
                "action": "revision_revert",
                "revision": int(revision_id),
                "weeks": summary,
                "counts": counts,
                "kept": kept,
            },
        )
    # A limit change that caused this revision goes back with it (#332), so a later
    # rebuild does not apply it again.
    from vibesynergy.query import limits

    undone = limits.undo_revision(engine, int(revision_id), author=author, today=today)
    out = {"revision": int(revision_id), "version": n, "restored": counts, "kept": kept}
    if undone:
        out["limits"] = undone
    return out


def _give_back(conn: Any, plan_id: str, restored: dict[str, list[dict[str, Any]]], n: int) -> None:
    """The hours and target time of sessions an undo puts back after they were left out (#256),
    or leaves out again, where the week itself could not go back because a later change of the
    equipment wrote it once more. Hours set for another reason since stay."""
    from vibesynergy.query.plan import family

    done = {w["monday"] for w in restored["weeks"]}
    done_targets = {(t["monday"], t["sport"]) for t in restored["targets"]}

    def by_equipment(version: int) -> bool:
        said = conn.execute(
            select(plan_version.c.summary).where(
                plan_version.c.plan_id == plan_id, plan_version.c.n == version
            )
        ).scalar()
        ident = said.get("revision") if isinstance(said, dict) else None
        cause = conn.execute(
            select(plan_revision.c.cause).where(plan_revision.c.id == ident)
        ).scalar()
        return "equipment" in (cause or {})

    def gone_by_equipment(week: int, sport: str) -> bool:
        """Whether a change of the equipment was the last one to write this absent target."""
        rows = conn.execute(
            select(plan_revision.c.changes, plan_revision.c.cause)
            .where(plan_revision.c.plan_id == plan_id, plan_revision.c.status == APPLIED)
            .order_by(plan_revision.c.id.desc())
        )
        for row in rows:
            for item in (row.changes or {}).get("targets") or []:
                if (item["week"], item["sport"]) == (week, sport):
                    return not item["after"] and "equipment" in (row.cause or {})
        return False

    changed: set[Any] = set()  # what this undo wrote itself already
    for item in restored["sessions"]:
        was, now = (
            ((item[k] or {}).get("workout") or {}).get(LEFT_OUT) for k in ("before", "after")
        )
        if bool(was) == bool(now) or not item["after"]:
            continue
        # A swim that stays out of the plan and only gets or loses its mark moves no hours.
        planned = ((item["before"] or {}) if now else item["after"]).get("status") == "planned"
        if not planned:
            continue
        mark, sign = (was or now or {}), (1 if was else -1)
        monday = _monday(date.fromisoformat(item["after"]["date"]))
        sport = family(item["after"]["sport"]) or ""
        week = _weeks(conn, plan_id).get(monday)
        if week is None:
            continue
        place = {"week": week["n"], "monday": monday.isoformat(), "sport": sport}
        if place["monday"] not in done and (monday in changed or by_equipment(week["version"])):
            had = dict(week["hours"] or {})
            hours = had.get(sport, 0) + sign * int(mark.get("hours_s") or 0) / 3600
            had[sport] = round(max(0.0, hours), 2)
            state = {**(_week_state(week) or {}), **plan_model.week_fields(hours=had)}
            _write_week(conn, plan_id, place, state, n)
            changed.add(monday)
        target = (
            conn.execute(
                select(plan_target).where(
                    plan_target.c.plan_id == plan_id,
                    plan_target.c.week == week["n"],
                    plan_target.c.sport == sport,
                )
            )
            .mappings()
            .first()
        )
        key = (place["monday"], sport)
        if key in done_targets:
            continue
        # A target of nothing but the swims left out is gone altogether.
        ours = by_equipment(target["version"]) if target else gone_by_equipment(week["n"], sport)
        if key in changed or ours:
            had_s = (target["time_s"] or 0) if target else 0
            time_s = max(0, had_s + sign * int(mark.get("target_s") or 0))
            state = {**dict.fromkeys(TARGET_KEYS), **(_target_state(target) or {})}
            state["time_s"] = time_s or None
            _write_target(conn, plan_id, place, state if any(state.values()) else None, n)
            changed.add(key)


def _label(kind: str, item: dict[str, Any]) -> dict[str, Any]:
    if kind == "sessions":
        return {"id": item["id"]}
    if kind == "targets":
        return {"week": item["week"], "sport": item["sport"]}
    return {"week": item["week"]}


def add_comment(engine: Engine, revision_id: int, text: str, *, author: str) -> dict[str, Any]:
    """The athlete's comment on a revision ("Commentaar geven"); the AI coach reads it."""
    try:
        found = change_entry.add_comment(
            engine, change_entry.PLAN_REVISION, revision_id, text, author=author
        )
    except LookupError:
        raise LookupError(f"no plan revision {revision_id}") from None
    return {
        "id": found["id"],
        "revision_id": int(revision_id),
        "at": found["at"],
        "text": found["text"],
    }


def applied_since(engine: Engine, since: Any) -> list[dict[str, Any]]:
    """Revisions applied after ``since`` (for the notification), oldest first."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                plan_revision.c.id,
                plan_revision.c.reason,
                plan_revision.c.flags,
                plan_revision.c.created_at,
                plan_revision.c.author,
                plan_revision.c.cause,
            )
            .where(plan_revision.c.created_at > since)
            .order_by(plan_revision.c.id)
        ).mappings()
        return [{**r, "cause": _public(r["cause"])} for r in rows]


# --- the AI coach's fine-tuning and the comments it read (#229, phase 3) -----------------------


def _item_key(kind: str, item: dict[str, Any]) -> Any:
    if kind == "sessions":
        return item["id"]
    if kind == "targets":
        return (item["week"], item["sport"])
    return item["week"]


def merge_changes(
    base: dict[str, list[dict[str, Any]]], extra: dict[str, list[dict[str, Any]]]
) -> dict[str, list[dict[str, Any]]]:
    """A revision's changes with later changes to the same plan on top: an item already in
    the revision keeps its state before and takes the new state after; a new item is added;
    an item that ends where it began is no change any more. Undo stays item-wise."""
    out: dict[str, list[dict[str, Any]]] = {}
    for kind in ("weeks", "targets", "sessions"):
        items = [dict(i) for i in base.get(kind) or []]
        index = {_item_key(kind, i): n for n, i in enumerate(items)}
        for item in extra.get(kind) or []:
            key = _item_key(kind, item)
            if key in index:
                items[index[key]]["after"] = item["after"]
            else:
                index[key] = len(items)
                items.append(dict(item))
        out[kind] = [i for i in items if i["before"] != i["after"]]
    # The hours fields per week: the first state before, the last state after.
    hours: dict[str, dict[str, Any]] = {}
    for changes in (base, extra):
        for item in [*(changes.get("weeks") or []), *(changes.get("hours") or [])]:
            detail = item.get("hours_detail")
            if not detail:
                continue
            first = hours.get(item["monday"])
            hours[item["monday"]] = {
                "week": item["week"],
                "monday": item["monday"],
                "hours_detail": {
                    "before": first["hours_detail"]["before"] if first else detail["before"],
                    "after": detail["after"],
                },
            }
    for item in out["weeks"]:
        found = hours.pop(item["monday"], None)
        if found:
            item["hours_detail"] = found["hours_detail"]
    changed = [
        hours[k]
        for k in sorted(hours)
        if hours[k]["hours_detail"]["before"] != hours[k]["hours_detail"]["after"]
    ]
    if changed:
        out["hours"] = changed
    return out


def _update_feed(conn: Any, revision: dict[str, Any], text: str, change: dict[str, Any]) -> None:
    """The revision's own feed entry, brought up to date after a fine-tuning."""
    from vibesynergy.store.schema import coach_decision_log

    rows = conn.execute(
        select(coach_decision_log.c.id, coach_decision_log.c.meta).where(
            coach_decision_log.c.entry_type == "plan_change",
            coach_decision_log.c.plan_version_id == str(revision["version"]),
        )
    ).all()
    for ident, meta in rows:
        plan_meta = (meta or {}).get("plan") or {}
        if plan_meta.get("action") != "revision" or plan_meta.get("revision") != revision["id"]:
            continue
        conn.execute(
            update(coach_decision_log)
            .where(coach_decision_log.c.id == ident)
            .values(text=text[:REASON_LIMIT], meta={**meta, "plan": {**plan_meta, **change}})
        )


def _keys(changes: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Which sessions, weeks and targets ``changes`` are about."""
    names = {"sessions": ("id",), "weeks": ("monday",), "targets": ("monday", "sport")}
    return {
        kind: [{k: i[k] for k in keys} for i in changes.get(kind) or []]
        for kind, keys in names.items()
    }


def _said(tuning: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The fine-tuning as shown: without what a later rebuild reads (``coach_changes``,
    ``plan_builder.standing``)."""
    return [{k: v for k, v in t.items() if k not in ("own", "wrote")} for t in tuning or []]


def _coach_label(language: str) -> str:
    """The prefix of a fine-tuning line in the revision's entry (#273)."""
    return "AI coach" if language == "en" else "AI-coach"


def _note_key(flag: dict[str, Any]) -> tuple[Any, ...]:
    return (flag.get("kind"), flag.get("setting"), flag.get("rule"), flag.get("text"))


def _first_before(cause: dict[str, Any] | None, key: str = "equipment") -> dict[str, Any]:
    """The choice from before the revision, when it has one already."""
    kit = (cause or {}).get(key) or {}
    return {"before": kit["before"]} if "before" in kit else {}


def note(engine: Engine, revision_id: int, kept: dict[str, Any]) -> None:
    """Keep ``kept`` in the cause of a revision that stands, as one of ``HIDDEN``."""
    where = (plan_revision.c.id == int(revision_id), plan_revision.c.status == APPLIED)
    with engine.begin() as conn:
        cause = conn.execute(select(plan_revision.c.cause).where(*where)).scalar()
        conn.execute(update(plan_revision).where(*where).values(cause={**(cause or {}), **kept}))


def note_agreements(engine: Engine, revision_id: int, agreements: dict[str, Any]) -> None:
    """The standing agreements before and after a change that this revision already follows in
    all its sessions: kept in its cause, so its undo puts them back (as ``amend`` does)."""
    found = select(plan_revision.c.plan_id, plan_revision.c.cause).where(
        plan_revision.c.id == int(revision_id), plan_revision.c.status == APPLIED
    )
    with engine.connect() as conn:
        row = conn.execute(found).first()
    if row is None:
        return
    with engine.begin() as conn:
        plan_model.hold(conn, row.plan_id)
        row = conn.execute(found).first()
        if row is None:
            return
        kit = {**agreements, **_first_before(row.cause, "agreements")}
        conn.execute(
            update(plan_revision)
            .where(plan_revision.c.id == int(revision_id))
            .values(cause={**(row.cause or {}), "agreements": kit})
        )


def amend(
    engine: Engine,
    revision_id: int,
    *,
    reason: str,
    author: str,
    today: date,
    horizon_end: date,
    weeks: list[dict[str, Any]] | None = None,
    targets: list[dict[str, Any]] | None = None,
    sessions: list[dict[str, Any]] | None = None,
    notes: list[dict[str, Any]] | None = None,
    language: str = "nl",
    equipment: dict[str, Any] | None = None,
    agreements: dict[str, Any] | None = None,
    own: bool = False,
    read_at: int | None = None,
    limit: bool = False,
    builder: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The AI coach's fine-tuning of an applied revision (the replan task, #229 phase 3).
    ``notes``: what the builder must name when it rebuilt part of the season inside the run
    (a setting that did not fit, a missing rule; #245), added to the revision's flags.
    ``equipment``: the choice before and after when the run changed it (``equipment_plan``),
    kept in the cause with the earliest ``before``, so the undo puts it back; ``agreements``:
    the same for the standing agreements about exercises (``standing_agreements``).
    ``own``: the AI coach's own changes with its reason (not the builder's inside the run),
    which a later rebuild keeps while they still apply (``coach_changes``).
    ``builder``: which builder made the plan (``template_season``), kept in the cause.

    The changes go in one new plan version and become part of the revision itself: its items
    take their new state after (the state before stays), its flags are worked out again,
    its feed entry says what the AI coach changed and why, and ``tuning`` records it. So one
    undo ("Herstellen") still reverts the whole revision, the fine-tuning included. Applied
    at once, like the revision (the athlete's decision of 01-12-2026)."""
    from vibesynergy.query import coach_changes

    if not (reason or "").strip():
        raise ValueError("a reason is required")
    # The version first, then the revision: undoing or tuning it makes a new version, so it is
    # still this one when the version is (``plan_model.hold``).
    with engine.connect() as conn:
        own_plan = select(plan_revision.c.plan_id).where(plan_revision.c.id == int(revision_id))
        plan_id = conn.execute(own_plan).scalar()
        if plan_id is None:
            raise LookupError(f"no plan revision {revision_id}")
        if read_at is None:
            read_at = plan_model.version_now(engine, plan_id)
        row = (
            conn.execute(select(plan_revision).where(plan_revision.c.id == int(revision_id)))
            .mappings()
            .one()
        )
    if row["status"] != APPLIED:
        raise ValueError(f"plan revision {revision_id} is {row['status']}: not changed")
    revision = dict(row)
    changes = _diff(
        engine,
        plan_id,
        weeks=weeks or [],
        targets=targets or [],
        sessions=sessions or [],
        today=today,
    )
    counts = change_counts(changes)
    out: dict[str, Any] = {"revision": int(revision_id), "version": None, "counts": counts}
    if not any(counts.values()):
        return out
    merged = merge_changes(revision["changes"], changes)
    kept_flags = [
        f
        for f in revision["flags"] or []
        if f.get("kind") not in ("large_beyond_horizon", "no_clear_cause", "week_note_stale")
    ]
    seen = {_note_key(f) for f in kept_flags}
    for note in notes or []:
        if _note_key({"kind": "setting", **note}) not in seen:
            kept_flags.append(note)
            seen.add(_note_key({"kind": "setting", **note}))
    found = flags(
        engine,
        merged,
        cause=revision["cause"],
        horizon_end=horizon_end,
        notes=kept_flags,
        plan_id=plan_id,
    )
    note = reason.strip()[:REASON_LIMIT]
    now = utc_now()
    with engine.begin() as conn:
        plan_model.hold(conn, plan_id, read_at)
        # Read here, where nobody else writes: a change of the cause makes no plan version.
        own_cause = select(plan_revision.c.cause).where(plan_revision.c.id == int(revision_id))
        cause = conn.execute(own_cause).scalar()
        if equipment is not None:
            cause = {**(cause or {}), "equipment": {**equipment, **_first_before(cause)}}
        if agreements is not None:
            kit = {**agreements, **_first_before(cause, "agreements")}
            cause = {**(cause or {}), "agreements": kit}
        if builder is not None:
            cause = {**(cause or {}), "builder": builder}
        if not limit:
            plan_guard.refuse(engine, conn, plan_id, changes)
        by = _begin_earlier(conn, plan_id, changes)
        if by:
            merged = merge_changes(plan_model.renumbered(revision["changes"], by), changes)
        n = plan_model._bump(  # pyright: ignore[reportPrivateUsage]
            conn,
            plan_id,
            author=author,
            reason=f"{note} (revision {int(revision_id)}, fine-tuned by the AI coach)",
            summary={"revision": int(revision_id), "tuning": counts},
        )
        for item in changes["weeks"]:
            _write_week(conn, plan_id, item, item["after"], n)
        for item in changes["targets"]:
            _write_target(conn, plan_id, item, item["after"], n)
        for item in changes["sessions"]:
            _write_session(conn, plan_id, item["id"], item["after"], n)
        _ensure_plan_end(conn, plan_id, changes)
        tuning = [
            *(revision.get("tuning") or []),
            {
                "at": now.isoformat(),
                "author": author,
                "reason": note,
                "version": n,
                "counts": counts,
                **({"own": coach_changes.record(changes)} if own else {"wrote": _keys(changes)}),
            },
        ]
        conn.execute(
            update(plan_revision)
            .where(plan_revision.c.id == int(revision_id))
            .values(changes=merged, flags=found, tuning=tuning, cause=cause)
        )
        lines = [_entry_text(revision["reason"], found, language)]
        lines += [f"{_coach_label(language)}: {t['reason']}" for t in tuning]
        _update_feed(
            conn,
            revision,
            "\n".join(lines),
            {
                "flags": found,
                "weeks": week_summary(merged),
                "counts": change_counts(merged),
                "tuning": _said(tuning),
            },
        )
    out.update(version=n, flags=found, weeks=week_summary(merged))
    return out


def mark_interrupted(engine: Engine, revision_id: int, language: str = "nl") -> bool:
    """A newer change interrupted the AI coach's fine-tuning of this revision (#267): its
    flags and its feed entry say so. What was applied stays, and one undo still reverts the
    whole revision. False when it already said so. ``language``: the athlete's (#273)."""
    with engine.begin() as conn:
        row = (
            conn.execute(select(plan_revision).where(plan_revision.c.id == int(revision_id)))
            .mappings()
            .first()
        )
        if row is None:
            raise LookupError(f"no plan revision {revision_id}")
        found = list(row["flags"] or [])
        if any(f.get("kind") == "interrupted" for f in found):
            return False
        found.append({"kind": "interrupted", "at": utc_now().isoformat()})
        conn.execute(
            update(plan_revision).where(plan_revision.c.id == int(revision_id)).values(flags=found)
        )
        lines = [_entry_text(row["reason"], found, language)]
        lines += [f"{_coach_label(language)}: {t['reason']}" for t in row["tuning"] or []]
        _update_feed(conn, dict(row), "\n".join(lines), {"flags": found, "interrupted": True})
    return True


def open_comments(
    engine: Engine, *, exclude_author: str | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    """Comments on the plan's revisions that no replan run has read yet, oldest first, with
    the revision they are about. ``exclude_author``: the AI coach's own (it never answers
    itself)."""
    out = []
    for item in change_entry.open_comments(
        engine, subject=change_entry.PLAN_REVISION, exclude_author=exclude_author, limit=limit
    ):
        about = item.pop("about")
        out.append(
            {
                **_comment(item),
                "revision": {
                    "reason": about["title"],
                    "status": about["status"],
                    "created_at": about["created_at"],
                },
            }
        )
    return out


def mark_read(engine: Engine, comment_ids: list[int], run_id: int | None) -> int:
    """The replan run read these comments: they no longer start a replan or show as open."""
    return change_entry.mark_read(engine, comment_ids, run_id)


def answer_comment(
    engine: Engine, comment_id: int, text: str, *, run_id: int | None = None
) -> dict[str, Any]:
    """The AI coach's answer to one comment on a revision: stored with it, and read."""
    try:
        found = change_entry.answer_comment(
            engine, comment_id, text, run_id=run_id, subject=change_entry.PLAN_REVISION
        )
    except LookupError:
        raise LookupError(f"no revision comment {comment_id}") from None
    return {"id": found["id"], "revision_id": found["subject_id"], "answer": found["answer"]}
