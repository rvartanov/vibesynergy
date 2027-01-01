"""Plan horizon guard: is every planned session of the coming days on Garmin?

Deterministic and read-only. A workout of VibeSynergy's plan (the only plan, #111) counts as
on Garmin when the calendar merge in ``plan.plan`` folded at least one Garmin copy into it
(intervals.icu's push, VibeSynergy's own strength workout, a brick's multisport copy). Other
Garmin workouts (Garmin Coach, one added by hand) are not VibeSynergy's: the guard neither
checks nor lists them (#153). Two copies matched by name are a duplicate. For a session
VibeSynergy delivers itself, that is its own copy (in the delivery ledger) next to a
same-name workout it did not create: an earlier intervals.icu push or the athlete's own.
VibeSynergy never removes that one (#302); the guard names it, so the athlete can.

The window is the plan horizon, the one setting ``prefs.horizon_days`` (#229: 9 days by
default, 7 to 14 in Settings): ``window`` and ``for_runtime`` read it. Sessions intervals.icu
still delivers are checked only ``PUSH_DAYS`` ahead, as far as it pushes.

Two more checks:
- content: a workout VibeSynergy delivers itself must carry the plan's current content (the
  delivery fingerprint equals the plan's). A plan change (the session's plan version) older
  than an hour that is still not on Garmin is ``outdated`` (the delivery job runs every few
  minutes). Delivery reads the plan's own content; a change in intervals.icu is no change.
- cause (#232): each missing session says why. ``pending`` (changed in the last
  ``PENDING``, or just delivered and not yet seen by a calendar sync) is listed apart and is
  no warning; else ``garmin_refused`` (VibeSynergy delivers it and Garmin refused, with
  Garmin's error), ``mirror_refused`` (intervals.icu delivers it and refused the copy, with
  its error), ``copy_off`` (only intervals.icu could pass it on and the copy is switched
  off, #207), ``sent`` (delivered, but the last Garmin calendar sync did not list it yet) or
  ``not_sent`` (nothing went wrong that VibeSynergy knows of: not sent yet). ``no_steps``
  (#445): the session has no ``[garmin]`` block or no steps, so it cannot reach the watch
  (an earlier copy may still be there); ``error`` says what is missing.
- fill: the coach keeps the plan filled up to the last day of the window. Single rest days are
  normal, so the plan is ``behind`` when its last day, a workout or a race, is two or more
  days before the window's end. A plan whose first week is still to come is not behind; one that
  has a gap says when it goes on (``resumes``). A session after the window, within ``GOES_ON``
  of that last
  day, means that the plan goes on (#991). Without a plan (nothing planned in the last four
  weeks or ahead) nothing is behind: ``has_plan`` is false and the pages say "no plan"
  instead.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.core.timeutil import Window, utc_now
from vibesynergy.query import equipment
from vibesynergy.query import plan as plan_q
from vibesynergy.store.schema import garmin_strength_delivery

# intervals.icu pushes about six days ahead; sessions it still delivers (indoor rides for
# Zwift, sports not switched to VibeSynergy) are checked only that far.
PUSH_DAYS = 6
# How long a plan change may wait for VibeSynergy's delivery job before it counts as outdated.
DELIVERY_GRACE = timedelta(hours=1)
# A session changed (or delivered) this recently is on its way: pending, not missing (#232).
PENDING = timedelta(minutes=15)
# A workout that was sent is listed by the next reads of Garmin's calendar (at least hourly).
LISTED_WITHIN = timedelta(hours=2)
# Why a session is not on Garmin, for the pages (``cause_text``).
CAUSES = {
    "mirror_refused": "intervals.icu did not accept it, so it cannot pass it on.",
    "copy_off": "The copy to intervals.icu is off, so nothing passes it on.",
    "garmin_refused": "Garmin did not accept it.",
    "sent": "It was sent, but it is not in Garmin's calendar.",
    "not_sent": "It has not been sent yet.",
    "no_steps": "Not on your watch: this session has no steps.",
}


# A session planned as a choice ("Vrijdag optie: rust, pilates of zwemmen", "optioneel",
# "keuzedag") need not be on the watch: it is no problem when it is missing.
_OPTIONAL = re.compile(r"\b(optie|optioneel|keuzedag|optional|option)\b", re.IGNORECASE)


def optional(title: str | None) -> bool:
    return bool(_OPTIONAL.search(title or ""))


def window(data_dir: Any, today: date) -> tuple[date, date]:
    """The plan horizon from ``today``: its first and last day (the one setting, #229)."""
    from vibesynergy.portal import prefs

    return today, today + timedelta(days=prefs.horizon_days(data_dir) - 1)


def status(
    engine: Any,
    today: date,
    days: int,
    vibesynergy_sports: tuple[str, ...] = (),
    now: datetime | None = None,
    mark: str | dict[str, str] | None = None,
    copy_on: bool = True,
    pool_m: float = equipment.POOL_M,
    data_dir: Any = None,
) -> dict[str, Any]:
    end = today + timedelta(days=days - 1)
    calendar = plan_q.plan(engine, Window(today, end), today, include_sync_status=False)
    missing: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    absent: list[tuple[dict[str, Any], dict[str, Any], bool]] = []
    checked = 0
    ours, settling = _ledger(engine)
    gaps = _off_watch(engine, today, days)
    no_steps: list[dict[str, Any]] = []
    for item in calendar["items"]:
        if (
            item.get("source") not in plan_q.PLAN_SOURCES
            or item.get("kind") not in plan_q.TRAINING_KINDS
        ):
            continue
        day = item["date"] if isinstance(item["date"], date) else date.fromisoformat(item["date"])
        if not today <= day <= end:
            continue
        own = _vibesynergy_delivers(item, vibesynergy_sports)
        if not own and day > today + timedelta(days=PUSH_DAYS - 1):
            continue
        checked += 1
        if item.get("status") in ("done", "changed"):
            continue  # a session that is done needs no workout on the watch any more
        copies = item.get("garmin_copies") or []
        entry = {"date": day.isoformat(), "title": item.get("title")}
        gap = gaps.get(str(item.get("session_id") or ""))
        if gap and not optional(item.get("title")):
            # No block or steps (#445): it cannot reach the watch, whatever copy is there.
            no_steps.append(
                {**entry, "session_id": item["session_id"], "cause": "no_steps", "error": gap}
            )
            continue
        if not copies:
            if not optional(item.get("title")):
                absent.append((item, entry, own))
        elif not own and sum(1 for c in copies if c.get("match") == "name") > 1:
            duplicates.append(entry)
        elif own and day not in settling and _foreign_copy(copies, ours):
            # VibeSynergy leaves a same-name workout it did not create alone (#302): the
            # athlete sees it here and removes it by hand if it is a second copy.
            duplicates.append(entry)
    now = now or utc_now()
    missing, pending = _causes(engine, absent, now, copy_on)
    missing = sorted(no_steps + missing, key=lambda e: e["date"])
    outdated = _outdated(engine, today, end, vibesynergy_sports, now, mark, pool_m)
    has_plan = bool(checked) or _has_plan(engine, today)
    fill = {"planned_through": None, "behind": False}
    if has_plan:
        fill = _fill(engine, today, end, data_dir)
    level = "ok" if not (missing or duplicates or outdated or fill["behind"]) else "warn"
    return {
        "level": level,
        "from": today.isoformat(),
        "through": end.isoformat(),
        "checked": checked,
        "missing": missing,
        "pending": pending,
        "duplicates": duplicates,
        "outdated": outdated,
        "fill": fill,
        "has_plan": has_plan,
    }


def _causes(
    engine: Any,
    absent: list[tuple[dict[str, Any], dict[str, Any], bool]],
    now: datetime,
    copy_on: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The sessions not on Garmin, split into missing (with their cause) and pending."""
    ids = [str(item["session_id"]) for item, _, _ in absent if item.get("session_id")]
    changed: dict[str, Any] = {}
    sent: dict[str, Any] = {}
    refused: dict[str, str] = {}
    if engine is not None and ids:
        from vibesynergy.query import plan_model
        from vibesynergy.store.schema import plan_link

        changed = plan_model.changed_at(engine, ids)
        with engine.connect() as conn:
            sent = {
                r.session_id: r
                for r in conn.execute(
                    select(garmin_strength_delivery).where(
                        garmin_strength_delivery.c.session_id.in_(ids)
                    )
                )
            }
            refused = dict(
                conn.execute(
                    select(plan_link.c.session_id, plan_link.c.last_error).where(
                        plan_link.c.target == "intervals",
                        plan_link.c.session_id.in_(ids),
                        plan_link.c.last_error.is_not(None),
                    )
                ).all()
            )
    read_at = _calendar_read_at(engine)
    missing: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for item, entry, own in absent:
        ident = item.get("session_id")
        found = {**entry, "session_id": ident}
        key = str(ident) if ident else ""
        since = changed.get(key)
        row = sent.get(key)
        fresh_delivery = (
            own
            and row is not None
            and row.state == "delivered"
            and not row.last_error
            and row.updated_at is not None
            and _still_coming(row.updated_at, now, read_at)
        )
        if (since is not None and now - since < PENDING) or fresh_delivery:
            pending.append(found)
        elif own and row is not None and row.last_error:
            missing.append({**found, "cause": "garmin_refused", "error": row.last_error})
        elif own and row is not None and row.state == "delivered":
            missing.append({**found, "cause": "sent", "error": None})
        elif not own and not copy_on:
            missing.append({**found, "cause": "copy_off", "error": None})
        elif not own and key in refused:
            missing.append({**found, "cause": "mirror_refused", "error": refused[key]})
        else:
            missing.append({**found, "cause": "not_sent", "error": None})
    return missing, pending


def _calendar_read_at(engine: Any) -> datetime | None:
    if engine is None:
        return None
    from vibesynergy.query import garmin_strength

    return garmin_strength._calendar_synced_at(engine)


def _still_coming(sent: datetime, now: datetime, read_at: datetime | None) -> bool:
    """Garmin's calendar had no fair chance to list a workout that was sent then."""
    if now - sent < LISTED_WITHIN:
        return True
    return read_at is None or _naive(read_at) < _naive(sent)


def delivery_problems(found: dict[str, Any]) -> list[dict[str, Any]]:
    """What went wrong on the way to Garmin and stays wrong until something is done. Not in
    it: a copy the athlete switched off, and a session that came into the window today and
    is still to be sent."""
    missing = [
        m
        for m in found["missing"]
        if m["cause"] != "copy_off"
        and not (m["cause"] == "not_sent" and m["date"] >= found["through"])
    ]
    return sorted([*missing, *found["outdated"]], key=lambda e: e["date"])


def _off_watch(engine: Any, today: date, days: int) -> dict[str, str]:
    """The window's sessions that cannot reach the watch, with why (#445)."""
    if engine is None:
        return {}
    from vibesynergy.query import garmin_strength

    try:
        return garmin_strength.off_watch(engine, today, days - 1)
    except Exception:  # the guard must still answer
        return {}


def _ledger(engine: Any) -> tuple[set[str], set[date]]:
    """The Garmin calendar ids VibeSynergy delivered (``workout:<scheduled id>``), and the
    days whose deliveries the last Garmin calendar sync has not seen yet (a replaced copy of
    ours may still be listed there)."""
    if engine is None:
        return set(), set()
    from vibesynergy.query import garmin_strength

    synced = garmin_strength._calendar_synced_at(engine)
    ours: set[str] = set()
    settling: set[date] = set()
    with engine.connect() as conn:
        for row in conn.execute(select(garmin_strength_delivery)).mappings():
            if row["scheduled_id"]:
                ours.add(f"workout:{row['scheduled_id']}")
            updated, day = row["updated_at"], row["event_date"]
            if updated is None or day is None:
                continue
            if synced is None or _naive(synced) < _naive(updated) + garmin_strength.SEEN_AFTER:
                settling.add(day if isinstance(day, date) else date.fromisoformat(str(day)))
    return ours, settling


def _naive(moment: datetime) -> datetime:
    return moment.replace(tzinfo=None) if moment.tzinfo else moment


def _foreign_copy(copies: list[dict[str, Any]], ours: set[str]) -> bool:
    """VibeSynergy's own delivery and, next to it, a same-name Garmin workout that is not."""
    named = [str(c.get("source_id")) for c in copies if c.get("match") == "name"]
    return any(i in ours for i in named) and any(i not in ours for i in named)


def cause_text(tr: Any, cause: str | None) -> str:
    """The cause of a missing session in the reader's language ("" when unknown)."""
    return tr(CAUSES[cause]) if cause in CAUSES else ""


def _vibesynergy_delivers(item: dict[str, Any], sports: tuple[str, ...]) -> bool:
    """VibeSynergy itself puts this session on Garmin: strength, pilates, mobility and core always,
    endurance sports when switched on (indoor rides stay with intervals.icu for Zwift)."""
    family = plan_q.family(item.get("sport"))
    if family in ("strength", "mobility", "core", "pilates"):
        return True
    # The calendar row's sport is the family ("cycling"); the plan's own type says "virtual".
    icu_type = (item.get("extra") or {}).get("icu_type") or ""
    sport = f"{item.get('sport') or ''} {icu_type}".lower()
    if family == "ride" and "virtual" in sport:
        return False
    return {"run": "run", "ride": "ride", "swim": "swim"}.get(family or "") in sports


def _outdated(
    engine: Any,
    today: date,
    end: date,
    sports: tuple[str, ...],
    now: datetime,
    mark: str | dict[str, str] | None = None,
    pool_m: float = equipment.POOL_M,
) -> list[dict[str, Any]]:
    """Workouts VibeSynergy delivers whose Garmin copy lacks the plan's current content."""
    if engine is None:
        return []
    from vibesynergy.query import garmin_endurance, garmin_strength, plan_model

    lookahead = (end - today).days
    mark = garmin_strength.MARK if mark is None else mark
    wanted = garmin_strength.desired(engine, today, lookahead, mark)
    wanted.update(garmin_endurance.desired(engine, today, sports, lookahead, mark, pool_m))
    if not wanted:
        return []
    with engine.connect() as conn:
        rows = {
            r.session_id: r
            for r in conn.execute(
                select(garmin_strength_delivery).where(
                    garmin_strength_delivery.c.session_id.in_(list(wanted))
                )
            )
        }
    # The plan changed when its session did, not when the copy in intervals.icu did.
    changed = plan_model.changed_at(
        engine, [p for w in wanted.values() for p in (w.get("parts") or [w["session_id"]])]
    )
    out = []
    for key, want in wanted.items():
        row = rows.get(key)
        if row is not None and row.state == "delivered" and row.fingerprint == want["fingerprint"]:
            continue
        parts = want.get("parts") or [key]  # a brick changes with either part
        stamps = [changed[p] for p in parts if changed.get(p) is not None]
        since = max(stamps) if stamps else None
        if since is not None and now - since < DELIVERY_GRACE:
            continue
        day = want["date"]
        out.append(
            {
                "date": day.isoformat() if isinstance(day, date) else str(day),
                "title": want["name"],
                "session_id": key,
                "error": row.last_error if row is not None else None,
            }
        )
    return sorted(out, key=lambda e: e["date"])


def _day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _fill(engine: Any, today: date, end: date, data_dir: Any = None) -> dict[str, Any]:
    """Does the plan go on past the window's end (one rest day at the end is fine)?
    ``planned_through`` is the plan's real last day. A race in the window counts as a planned
    day, and with the next session soon after that last day the days between are rest (#991)."""
    if engine is None:
        return {"planned_through": None, "behind": False}
    from vibesynergy.query import plan_model, plan_next_block, races

    own = plan_model.leading_plan(engine)
    if not own:
        return {"planned_through": None, "behind": True}
    # A plan without a race ends by itself (#1226): what is after it is not missing, and the
    # athlete has one proposal for it.
    if ends := plan_next_block.announces(engine, data_dir, today, end):
        return {"planned_through": ends.isoformat(), "behind": False}
    last = plan_model.last_planned_day(engine, own, today, end)
    if last is not None:
        last = max([last, *(_day(r["date"]) for r in races.rows(engine, today, last, end))])
    behind = last is None or (end - last).days >= 2
    soon, until = end + timedelta(days=1), (last or today) + GOES_ON
    if until >= soon and plan_model.last_planned_day(engine, own, soon, until) is not None:
        last, behind = plan_model.last_planned_day(engine, own, soon), False
    out = {"planned_through": last.isoformat() if last else None, "behind": behind}
    resumes = plan_model.first_planned_day(engine, own, soon) if behind else None
    if resumes is not None:
        starts = plan_model.first_week(engine, own)
        if starts is not None and starts > end:
            # The plan has yet to begin: nothing is behind before its first week.
            return {**out, "behind": False}
        out["resumes"] = resumes.isoformat()
    return out


# With no longer than this between two sessions the plan goes on: the days between are rest.
GOES_ON = timedelta(days=7)
# Nothing planned this long back, and nothing ahead: there is no plan to fall behind on.
PLAN_MEMORY = timedelta(days=28)


def _has_plan(engine: Any, today: date) -> bool:
    """Is there a plan at all: a workout planned in the last four weeks or ahead?"""
    if engine is None:
        return False
    from vibesynergy.query import plan_model

    own = plan_model.leading_plan(engine)
    return bool(own) and plan_model.last_planned_day(engine, own, today - PLAN_MEMORY) is not None


def for_runtime(rt: Any, day: date) -> dict[str, Any] | None:
    """The guard with the athlete's own horizon and delivered sports (portal, coach)."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import garmin_strength

    try:
        stored = prefs.load(rt.settings.data_dir)
        return status(
            rt.engine,
            day,
            prefs.horizon_days(rt.settings.data_dir),
            tuple(stored.get("garmin_delivery") or ()),
            mark=garmin_strength.marks_from(stored),
            pool_m=garmin_strength.pool_of(rt.settings.data_dir),
            data_dir=rt.settings.data_dir,
        )
    except Exception:  # a page or brief must still answer
        return None


def _own_copy(title: str | None) -> bool:
    """VibeSynergy's copies carried a sport emoji in front during the parallel week."""
    first = (title or "").strip()[:1]
    return bool(first) and not first.isalnum() and ord(first) > 0x2000


def _delivered(engine: Any) -> set[str]:
    """Garmin calendar ids (``workout:<scheduled id>``) VibeSynergy delivered itself. Since 7-11
    its copies carry no emoji, so the delivery ledger is what says a copy is ours."""
    from sqlalchemy import select

    from vibesynergy.store.schema import garmin_strength_delivery as d

    with engine.connect() as conn:
        rows = conn.execute(select(d.c.scheduled_id).where(d.c.scheduled_id.is_not(None)))
        return {f"workout:{row[0]}" for row in rows}


def compare(engine: Any, today: date, days: int) -> list[dict[str, Any]]:
    """Per planned session in the window: is intervals.icu's copy on the Garmin, is
    VibeSynergy's, and what else sits there (the parallel week before switching the
    intervals.icu push off per sport)."""
    end = today + timedelta(days=days - 1)
    calendar = plan_q.plan(engine, Window(today, end), today, include_sync_status=False)
    ours = _delivered(engine)
    rows = []
    for item in calendar["items"]:
        if (
            item.get("source") not in plan_q.PLAN_SOURCES
            or item.get("kind") not in plan_q.TRAINING_KINDS
        ):
            continue
        title = (item.get("title") or "").strip()
        found = item.get("garmin_copies") or []
        copies = [c.get("title") or "" for c in found]
        own = [
            c.get("title") or ""
            for c in found
            if str(c.get("source_id")) in ours or _own_copy(c.get("title"))
        ]
        theirs = [c for c in copies if c not in own and c.strip()[:12] == title[:12]]
        rows.append(
            {
                "date": str(item["date"]),
                "sport": item.get("sport"),
                "title": title,
                "intervals": bool(theirs),
                "vibesynergy": bool(own),
                "other": [c for c in copies if c not in own and c not in theirs],
            }
        )
    return rows
