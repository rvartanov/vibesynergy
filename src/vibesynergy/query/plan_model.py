"""The training plan as VibeSynergy's own model (docs/design/plan-model.md).

VibeSynergy is the only source of the plan (#111). The model is the plan: the writes here
change it, the readers (``query/plan.py`` and what builds on it: the advice, the reports,
the dashboard, the AI coach) read it through ``plan_layer`` and ``view``, and ``mirror``
copies each change one way to intervals.icu, which passes it on to other services. A change
made in intervals.icu is put back and never read as the plan.

``import_from_intervals`` is an explicit, one-time import (``vibesynergy plan import``): it
copies a plan that lives in intervals.icu into the model, after which VibeSynergy leads it.
It never runs by itself and never touches a plan VibeSynergy leads. ``shadow`` is the status
of a plan from before #111 that followed intervals.icu; migration 0053 made those lead.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, and_, delete, func, insert, or_, select, update

from vibesynergy.core import localisation
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import plan_conflict, sport_types, training_plan, workout_model
from vibesynergy.query.plan import family
from vibesynergy.store.schema import (
    audit_log,
    coach_decision_log,
    icu_event,
    plan,
    plan_link,
    plan_session,
    plan_target,
    plan_version,
    plan_week,
)

SUBJECT = 1
LEADING = "leading"  # VibeSynergy leads; intervals.icu is a one-way mirror
log = logging.getLogger(__name__)


def _week_number(external_id: str, prefix: str, kind: str) -> int | None:
    parts = external_id.split(":")
    if len(parts) >= 3 and parts[0] == prefix and parts[1] == kind and parts[2].isdigit():
        return int(parts[2])
    return None


def _read(engine: Engine, prefix: str) -> dict[str, Any]:
    weeks: dict[int, dict[str, Any]] = {}
    targets: dict[tuple[int, str], dict[str, Any]] = {}
    sessions: list[dict[str, Any]] = []
    unparsed: dict[str, list[str]] = {}
    with engine.connect() as conn:
        rows = list(
            conn.execute(
                select(icu_event).where(icu_event.c.external_id.like(f"{prefix}:%"))
            ).mappings()
        )
        first = min((r["date"] for r in rows), default=None)
        # Workouts in the plan period without the plan's key (group trainings, an optional
        # MTB ride the coach added by hand) belong to the plan too ( step 2).
        if first is not None:
            rows += list(
                conn.execute(
                    select(icu_event).where(
                        icu_event.c.category == "WORKOUT",
                        icu_event.c.date >= first,
                        or_(
                            icu_event.c.external_id.is_(None),
                            icu_event.c.external_id.not_like(f"{prefix}:%"),
                        ),
                    )
                ).mappings()
            )
        for row in rows:
            ext = row["external_id"] or ""
            if not ext.startswith(f"{prefix}:"):
                ext = f"{prefix}:icu:{row['id']}"
            raw = row["raw"] or {}
            if row["category"] == "NOTE" and (n := _week_number(ext, prefix, "week")) is not None:
                title = training_plan.parse_title(row["name"])
                weeks[n] = {
                    "n": n,
                    "monday": row["date"] - timedelta(days=row["date"].weekday()),
                    "phase": title["phase"],
                    "kind": title["kind"],
                    "hours_label": title["hours_label"],
                    "note": row["description"],
                }
            elif (
                row["category"] == "TARGET"
                and (n := _week_number(ext, prefix, "target")) is not None
            ):
                sport = ext.split(":")[3] if len(ext.split(":")) > 3 else (row["type"] or "")
                t = row["targets"] or {}
                targets[(n, sport)] = {
                    "week": n,
                    "sport": sport,
                    "time_s": t.get("time_target"),
                    "distance_m": t.get("distance_target"),
                    "load": t.get("load_target"),
                }
            elif row["category"] == "WORKOUT":
                parsed = workout_model.parse_intervals(row["description"])
                if parsed.unparsed:
                    unparsed[ext] = parsed.unparsed
                parts = ext.split(":")
                slot = parts[2] if len(parts) > 2 and parts[1] != "icu" else None
                sessions.append(
                    {
                        "id": ext,
                        "date": row["date"],
                        "slot": slot,
                        # intervals.icu's own type, in the plan's spelling (#232).
                        "sport": sport_types.lenient(row["type"]),
                        "name": row["name"],
                        "duration_s": raw.get("moving_time"),
                        "distance_m": raw.get("distance"),
                        "workout": {"steps": parsed.steps, "garmin_block": parsed.garmin_block},
                        "description": parsed.intro,
                        "status": "planned",
                        "_remote": (str(row["id"]), row["updated"]),
                        "_fp": fingerprint(
                            row["date"], row["name"], row["type"], _normalised(row["description"])
                        ),
                    }
                )
    return {"weeks": weeks, "targets": targets, "sessions": sessions, "unparsed": unparsed}


def _digest(found: dict[str, Any]) -> str:
    def clean(value: Any) -> Any:
        if isinstance(value, date):
            return value.isoformat()
        return value

    body = {
        # Bump when the import stores more: the next sync then imports once more (v2: the
        # intervals link fingerprints the mirror compares against).
        "format": 2,
        "weeks": [{k: clean(v) for k, v in w.items()} for _, w in sorted(found["weeks"].items())],
        "targets": [found["targets"][k] for k in sorted(found["targets"])],
        "sessions": sorted(
            (
                {k: clean(v) for k, v in s.items() if not k.startswith("_")}
                for s in found["sessions"]
            ),
            key=lambda s: s["id"],
        ),
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def import_from_intervals(
    engine: Engine,
    *,
    prefix: str,
    name: str | None = None,
    method: str | None = "friel",
    author: str = "import:intervals.icu",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Copy a plan from intervals.icu into the model, once; VibeSynergy leads it from then on.

    Explicit only (``vibesynergy plan import``), never after a sync. A plan VibeSynergy
    leads already is left alone. Returns what was found and done."""
    found = _read(engine, prefix)
    digest = _digest(found)
    dates = [s["date"] for s in found["sessions"]] + [w["monday"] for w in found["weeks"].values()]
    start = min(dates) if dates else None
    end = max(dates) + timedelta(days=6) if dates else None
    report: dict[str, Any] = {
        "plan_id": prefix,
        "weeks": len(found["weeks"]),
        "targets": len(found["targets"]),
        "sessions": len(found["sessions"]),
        "unparsed": found["unparsed"],
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "changed": False,
        "version": None,
    }
    with engine.begin() as conn:
        current = conn.execute(select(plan).where(plan.c.id == prefix)).mappings().first()
        if current and current["status"] == LEADING:
            # VibeSynergy leads: intervals.icu is a mirror and never overwrites the model.
            report["leading"] = True
            report["version"] = current["current_version"]
            return report
        last = (
            conn.execute(
                select(plan_version.c.summary)
                .where(plan_version.c.plan_id == prefix)
                .order_by(plan_version.c.n.desc())
                .limit(1)
            ).scalar()
            if current
            else None
        )
        if last and last.get("hash") == digest:
            report["version"] = current["current_version"] if current else None
            return report
        report["changed"] = True
        if dry_run:
            return report
        n = (current["current_version"] if current else 0) + 1
        now = utc_now()
        summary = {k: report[k] for k in ("weeks", "targets", "sessions")}
        summary["hash"] = digest
        summary["unparsed"] = len(found["unparsed"])
        conn.execute(
            insert(plan_version).values(
                plan_id=prefix,
                n=n,
                created_at=now,
                author=author,
                reason="one-time import from intervals.icu",
                summary=summary,
            )
        )
        values = {
            "name": name or (current["name"] if current else prefix),
            "method": method,
            "start": start,
            "end": end,
            "status": LEADING,
            "current_version": n,
            "updated_at": now,
        }
        if current:
            conn.execute(update(plan).where(plan.c.id == prefix).values(**values))
        else:
            conn.execute(insert(plan).values(id=prefix, subject_id=SUBJECT, **values))
        for table in (plan_week, plan_target, plan_session):
            conn.execute(delete(table).where(table.c.plan_id == prefix))
        ids = [s["id"] for s in found["sessions"]]
        conn.execute(
            delete(plan_link).where(
                plan_link.c.target == "intervals", plan_link.c.session_id.like(f"{prefix}:%")
            )
        )
        for w in found["weeks"].values():
            conn.execute(insert(plan_week).values(plan_id=prefix, version=n, **w))
        for t in found["targets"].values():
            conn.execute(insert(plan_target).values(plan_id=prefix, version=n, **t))
        for s in found["sessions"]:
            remote_id, remote_version = s["_remote"]
            row = {k: v for k, v in s.items() if not k.startswith("_")}
            conn.execute(insert(plan_session).values(plan_id=prefix, version=n, **row))
            conn.execute(
                insert(plan_link).values(
                    session_id=s["id"],
                    target="intervals",
                    remote_id=remote_id,
                    remote_version=remote_version.isoformat() if remote_version else None,
                    fingerprint=s["_fp"],
                    synced_at=now,
                )
            )
        report["version"] = n
        report["linked"] = len(ids)
    return report


def current_plan_id(engine: Engine) -> str | None:
    """The athlete's plan: one per install, the most recently changed one."""
    with engine.connect() as conn:
        return conn.execute(select(plan.c.id).order_by(plan.c.updated_at.desc())).scalar()


def _required_plan(engine: Engine, plan_id: str | None) -> str:
    found = plan_id or current_plan_id(engine)
    if not found:
        raise ValueError("no plan yet: make one with `vibesynergy plan create`")
    return found


_PLAN_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def create_plan(
    engine: Engine,
    *,
    name: str,
    start: date,
    end: date,
    reason: str,
    author: str,
    method: str | None = None,
    plan_id: str | None = None,
) -> dict[str, Any]:
    """A new, empty plan that VibeSynergy leads. Its id (default: from the name) is the
    start of every session id and the tag on its intervals.icu copies."""
    name = (name or "").strip()
    if not name:
        raise ValueError("a name is required")
    if not (reason or "").strip():
        raise ValueError("a reason is required")
    if end < start:
        raise ValueError("the plan ends before it starts")
    ident = plan_id or "-".join(re.findall(r"[a-z0-9]+", name.lower()))
    if not _PLAN_ID.fullmatch(ident):
        raise ValueError("a plan id has lower-case letters, digits and hyphens only")
    with engine.begin() as conn:
        insert_plan(
            conn,
            ident=ident,
            name=name,
            start=start,
            end=end,
            reason=reason,
            author=author,
            method=method,
        )
    return {"plan_id": ident, "version": 1}


def insert_plan(
    conn: Any,
    *,
    ident: str,
    name: str,
    start: date,
    end: date,
    reason: str,
    author: str,
    method: str | None = None,
) -> None:
    """The rows of a new, empty plan (version 1), in the caller's transaction."""
    now = utc_now()
    if conn.execute(select(plan.c.id).where(plan.c.id == ident)).scalar():
        raise ValueError(f"plan {ident!r} already exists")
    conn.execute(
        insert(plan_version).values(
            plan_id=ident,
            n=1,
            created_at=now,
            author=author,
            reason=reason,
            summary={"created": ident},
        )
    )
    conn.execute(
        insert(plan).values(
            id=ident,
            subject_id=SUBJECT,
            name=name,
            method=method,
            start=start,
            end=end,
            status=LEADING,
            current_version=1,
            updated_at=now,
        )
    )


def summary(
    engine: Engine, plan_id: str | None = None, *, counts: bool = True
) -> dict[str, Any] | None:
    """What the model holds for a plan (for checks and the shadow compare). ``counts=False``
    leaves out the number of weeks, targets and sessions, for a reader of the plan row alone."""
    plan_id = plan_id or current_plan_id(engine) or ""
    with engine.connect() as conn:
        row = conn.execute(select(plan).where(plan.c.id == plan_id)).mappings().first()
        if not row:
            return None
        if not counts:
            return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}
        count = lambda table: conn.execute(  # noqa: E731
            select(func.count()).select_from(table).where(table.c.plan_id == plan_id)
        ).scalar()
        return {
            **{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()},
            "weeks": count(plan_week),
            "targets": count(plan_target),
            "sessions": count(plan_session),
        }


def shadow_refresh(engine: Engine, settings: Any = None) -> dict[str, Any] | None:
    """After a sync: copy the plan to intervals.icu again (it never reads the plan from
    there, #111). Never breaks the sync."""
    try:
        return run_mirror(engine, settings)
    except Exception:  # the mirror must not stop the sync
        log.warning("plan mirror after sync failed", exc_info=True)
        return None


MIRROR_JOB = "plan_mirror"
# A replan run that has not saved for this long is taken as gone: the mirror stops waiting.
REVISION_STALE = timedelta(minutes=30)


def revision_in_progress(engine: Engine, now: Any = None) -> bool:
    """The AI coach's replan run (#229) is still writing its revision. The mirror waits
    for it, so a revision reaches intervals.icu as one batch (the builder's changes and the
    AI coach's tuning in one run), and the run queues that mirror when it ends."""
    from vibesynergy.store.schema import coach_run

    now = now or utc_now()
    with engine.connect() as conn:
        found = conn.execute(
            select(coach_run.c.id).where(
                coach_run.c.job == "replan",
                coach_run.c.status == "running",
                coach_run.c.updated_at >= now - REVISION_STALE,
            )
        ).first()
    return found is not None


MIRROR_WAIT = 600.0  # seconds a mirror run waits for another one before it gives up


class MirrorBusy(RuntimeError):
    """Another mirror run held the lock for longer than ``MIRROR_WAIT``."""


_local_mirror = threading.Lock()  # an engine without a database file (tests in memory)


def _lock_path(engine: Engine) -> Path | None:
    database = engine.url.database or ""
    if engine.url.get_backend_name() != "sqlite" or database in ("", ":memory:"):
        return None
    if database.startswith("file:"):
        database = database[len("file:") :].split("?", 1)[0]
    path = Path(database)
    return path.with_name(path.name + ".mirror.lock")


@contextmanager
def mirror_lock(engine: Engine, wait: float | None = None) -> Iterator[None]:
    """One mirror run at a time (#312): the mirror after a sync, the queued mirror job and
    ``vibesynergy plan mirror`` share this lock, across threads and processes, so two runs
    never create the same workout. A run waits for the other one; after ``wait`` seconds it
    raises ``MirrorBusy`` (a queued job is tried again). ``wait`` defaults to ``MIRROR_WAIT``."""
    wait = MIRROR_WAIT if wait is None else wait
    deadline = time.monotonic() + wait
    path = _lock_path(engine)
    if path is None:
        if not _local_mirror.acquire(timeout=max(wait, 0)):
            raise MirrorBusy("another plan mirror run is still busy")
        try:
            yield
        finally:
            _local_mirror.release()
        return
    import fcntl

    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "a") as stream:
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise MirrorBusy("another plan mirror run is still busy") from None
                time.sleep(0.2)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


COPY_PREF = "intervals_icu.plan_copy"  # the portal preference; absent = on


def copy_enabled(data_dir: Path) -> bool:
    """The athlete's switch for the copy to intervals.icu (#207), on unless switched off."""
    from vibesynergy.portal import prefs

    return prefs.load(data_dir).get(COPY_PREF) is not False


def run_mirror(engine: Engine, settings: Any = None) -> dict[str, Any] | None:
    """Mirror the current plan, and the races and events (``race_mirror``, #91), to
    intervals.icu now. Races are copied with or without a plan; nothing happens while
    intervals.icu is not set up. With the copy switched off (``copy_enabled``) nothing is
    copied and the copies still ahead are taken away (``withdraw``). One run at a time
    (``mirror_lock``)."""
    out: dict[str, Any] | None = None
    with mirror_lock(engine):
        for _ in range(3):
            before = settings is None or copy_enabled(settings.data_dir)
            out = _run_mirror(engine, settings)
            # Switched during the run (#207): a queued job is dropped while one runs, so this
            # run carries the new choice out itself.
            if settings is None or copy_enabled(settings.data_dir) == before:
                break
    return out


def _run_mirror(engine: Engine, settings: Any = None) -> dict[str, Any] | None:
    from vibesynergy.sources.intervals_icu import credentials
    from vibesynergy.sources.intervals_icu.client import IntervalsIcuClient

    if credentials.load() is None:
        return None
    run = utc_now().isoformat(timespec="microseconds")  # one run for the plan and the races
    if settings is not None and not copy_enabled(settings.data_dir):
        from vibesynergy.core.timeutil import today_in

        return withdraw(
            engine, IntervalsIcuClient.from_env(), today=today_in(settings.timezone), run=run
        )
    plan_id = current_plan_id(engine)
    out: dict[str, Any] | None = None
    rules = plan_conflict.limits(settings)
    if plan_id and revision_in_progress(engine):
        log.info("plan mirror: waits for the revision being written; the run queues it")
        out = {"deferred": True, "drift": []}
    elif plan_id and source(engine, plan_id) == "vibesynergy":
        horizon_end = None
        if settings is not None:
            from vibesynergy.core.timeutil import today_in
            from vibesynergy.query import horizon

            horizon_end = horizon.window(settings.data_dir, today_in(settings.timezone))[1]
        out = mirror(
            engine,
            IntervalsIcuClient.from_env(),
            plan_id=plan_id,
            run=run,
            rules=rules,
            horizon_end=horizon_end,
        )
        if out.get("put_back"):
            log.warning("plan: changed in intervals.icu, put back: %s", out["put_back"])
        if out.get("held"):
            log.warning("plan: changed in intervals.icu, not put back (held): %s", out["held"])
    from vibesynergy import i18n
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import race_mirror

    tr = i18n.for_settings(settings) if settings is not None else i18n.ENGLISH
    day = today_in(settings.timezone) if settings is not None else None
    copied = race_mirror.mirror(
        engine, IntervalsIcuClient.from_env(), today=day, tr=tr, run=run, rules=rules
    )
    if copied["errors"]:
        log.warning("race mirror: %s", copied["errors"])
    if out is None:
        return {"races": copied, "drift": []}
    out["races"] = copied
    return out


def withdraw(engine: Engine, client: Any, *, today: date, run: str) -> dict[str, Any]:
    """The copy is switched off (#207): delete the copies dated after ``today``, so no other
    service keeps an old plan. Only an event VibeSynergy made (or took over by the import) is
    deleted: one that carries the ``external_id`` of the item it is linked to, or, when a run
    stopped before it stored the link (#312), of a race or a plan item. Today and the past
    stay. A copy that
    could not be deleted keeps its link and is tried again at the next run; with nothing left
    this makes no call. Switching on again makes the copies anew."""
    from vibesynergy.query import icu_plan, race_mirror

    out: dict[str, Any] = {"off": True, "removed": [], "errors": [], "drift": []}
    if plan_conflict.held(engine, plan_conflict.INTERVALS):  # nothing is put back any more
        plan_conflict.resume(engine, plan_conflict.INTERVALS, by="switch")
    plan_id = current_plan_id(engine)
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                plan_link.c.session_id,
                plan_link.c.target,
                icu_event.c.id,
                icu_event.c.external_id,
                icu_event.c.updated,
                icu_event.c.raw,
            )
            .select_from(icu_event)
            .join(
                plan_link,
                and_(
                    icu_event.c.id == plan_link.c.remote_id,
                    plan_link.c.target.in_(("intervals", WEEK_LINK)),
                ),
                isouter=True,
            )
            .where(icu_event.c.date > today, icu_event.c.external_id.is_not(None))
            .order_by(icu_event.c.date, icu_event.c.external_id)
        ).all()
        sessions = set(conn.execute(select(plan_session.c.id)).scalars())
    weekly = (f"{plan_id}:week:", f"{plan_id}:target:")
    for r in rows:
        race = r.external_id.startswith(race_mirror.PREFIX)
        race_id = r.external_id.removeprefix(race_mirror.PREFIX)
        item = f"race:{race_id}" if race else r.external_id
        if r.session_id is None:
            if not (race or item in sessions or (plan_id and item.startswith(weekly))):
                continue
        elif r.session_id != item:
            continue
        try:
            icu_plan.delete_event(
                engine,
                client,
                reason=f"plan mirror: {item} copy switched off",
                expected_version=icu_plan.version_token(r.updated, r.raw or {}),
                event_id=r.id,
                author=MIRROR_AUTHOR,
                mirror_run=run,
            )
        except Exception as exc:  # one failure must not stop the others
            log.warning("could not remove %s from intervals.icu: %s", item, exc)
            out["errors"].append({"session_id": item, "error": str(exc)[:300]})
            continue
        if race:
            race_mirror.forget(engine, race_id)
        elif r.session_id is not None:
            with engine.begin() as conn:
                conn.execute(
                    delete(plan_link).where(
                        plan_link.c.session_id == r.session_id, plan_link.c.target == r.target
                    )
                )
        out["removed"].append(item)
    return out


def mirror_soon(jobs: Any) -> int | None:
    """After a change by the coach: a queued mirror job, so it does not wait for a sync."""
    return jobs.enqueue(MIRROR_JOB, {}, dedupe_key=MIRROR_JOB, priority=5)


# Copies from before #141 carry no run id; the writes of one run came within this window.
_OLD_RUN_WINDOW = timedelta(minutes=10)
_COPY_ITEMS = 20  # at most this many changes listed under the line in Settings


def last_copy(engine: Engine) -> dict[str, Any] | None:
    """The mirror's last copy to intervals.icu that changed something, from the audit log
    (Settings → Connections → intervals.icu, #141): when, how many changes, and which.
    ``None`` when it never wrote anything."""
    mine = (
        audit_log.c.actor == "plan",
        audit_log.c.author == MIRROR_AUTHOR,
        audit_log.c.action.like("icu.%"),
    )
    with engine.connect() as conn:
        last = (
            conn.execute(select(audit_log).where(*mine).order_by(audit_log.c.id.desc()).limit(1))
            .mappings()
            .first()
        )
        if last is None:
            return None
        run = (last["detail"] or {}).get("mirror_run")
        if run:
            same = func.json_extract(audit_log.c.detail, "$.mirror_run") == run
        else:
            same = audit_log.c.at >= last["at"] - _OLD_RUN_WINDOW
        rows = [
            dict(r)
            for r in conn.execute(
                select(audit_log.c.at, audit_log.c.action, audit_log.c.detail)
                .where(*mine, same, audit_log.c.id <= last["id"])
                .order_by(audit_log.c.id.desc())
            ).mappings()
        ]
    items = []
    for r in rows[:_COPY_ITEMS]:
        detail = r["detail"] or {}
        event = detail.get("after") or detail.get("before") or {}
        name = event.get("name") if isinstance(event, dict) else None
        if not name:
            name = str(detail.get("reason") or "").removeprefix("plan mirror:").strip()
        items.append({"at": r["at"].isoformat(), "action": r["action"], "name": name or None})
    return {"at": last["at"].isoformat(), "changes": len(rows), "items": items}


# VibeSynergy leads (step 3) -------------------------------------------------------------------


def fingerprint(day: Any, name: Any, sport: Any, text: str) -> str:
    body = json.dumps([str(day), name or "", sport or "", text], ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def _normalised(description: str | None) -> str:
    """intervals.icu text as the model would write it, so formatting is no difference."""
    return workout_model.to_intervals(workout_model.parse_intervals(description))


def session_text(row: dict[str, Any], *, display: bool = False) -> str:
    workout = row.get("workout") or {}
    loc = localisation.configured() if display and family(row.get("sport")) != "swim" else None
    return workout_model.render_text(
        workout_model.Workout(
            steps=workout.get("steps") or [],
            intro=row.get("description") or "",
            garmin_block=workout.get("garmin_block") or "",
        ),
        loc,
    )


def source(engine: Engine, plan_id: str | None = None) -> str:
    """Who leads the plan: always ``vibesynergy`` (#111). intervals.icu is never a source;
    kept so callers and the MCP keep one answer."""
    return "vibesynergy"


def set_session(
    engine: Engine,
    *,
    session_id: str | None,
    day: date,
    name: str,
    sport: str | None,
    description: str,
    reason: str,
    author: str,
    plan_id: str | None = None,
    slot: str | None = None,
    template: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create or change one session in the model. ``description`` is intervals.icu text.

    ``template`` records the workout-library template and method version that built it
    (#142, ``workout_rerender``); without it, a text that is exactly a template's workout
    under its name is recognised as one. A session written by hand records none, so a
    later method change never rebuilds it."""
    plan_id = _required_plan(engine, plan_id)
    if not (reason or "").strip():
        raise ValueError("a reason is required")
    sport, slot = kept(engine, session_id, sport, slot)
    session_id = session_id or place(engine, plan_id, day, slot, sport)[0]
    ident, row = session_row(
        engine,
        plan_id=plan_id,
        session_id=session_id,
        day=day,
        name=name,
        sport=sport,
        description=description,
        slot=slot,
        template=template,
        layer=stored_layer(engine, session_id),
    )
    sport = row["sport"]
    with engine.begin() as conn:
        # What it was set to: a later change leaves no other trace of it (``week_goals``).
        stamp = (row["workout"] or {}).get("template")
        made = {"date": day.isoformat(), "duration_s": row["duration_s"], "template": stamp}
        summary = {"session": ident, "as": made}
        n = _bump(conn, plan_id, author=author, reason=reason, summary=summary)
        before = conn.execute(
            select(plan_session.c.date).where(plan_session.c.id == ident)
        ).scalar()
        if before is not None:
            conn.execute(
                update(plan_session).where(plan_session.c.id == ident).values(version=n, **row)
            )
        else:
            conn.execute(insert(plan_session).values(id=ident, plan_id=plan_id, version=n, **row))
        _feed_change(
            conn,
            author=author,
            reason=reason,
            day=day,
            version=n,
            session_id=ident,
            change={
                "action": "session_add" if before is None else "session_change",
                "name": name,
                "sport": sport,
                "date": day.isoformat(),
                "from_date": before.isoformat() if before not in (None, day) else None,
            },
        )
    days = [day] if before in (None, day) else [before, day]
    filled = [item["now"] for item in row["workout"].get("filled") or []]
    return {
        "session_id": ident,
        "version": n,
        "checks": _checks(engine, plan_id, ident, days, name),
        **({"weights_filled": filled} if filled else {}),
    }


def stored_layer(engine: Engine, session_id: str | None) -> str | None:
    """The layer of a stored session: one of the season layer that is changed beyond the plan
    horizon still waits for it before it goes to the calendars (``season_beyond``)."""
    if not session_id:
        return None
    with engine.connect() as conn:
        workout = conn.execute(
            select(plan_session.c.workout).where(plan_session.c.id == session_id)
        ).scalar()
    return (workout or {}).get("layer")


def stored_sport(engine: Engine, session_id: str | None) -> str | None:
    """The stored sport of a session, for a write that does not name it again."""
    if not session_id:
        return None
    with engine.connect() as conn:
        return conn.execute(
            select(plan_session.c.sport).where(plan_session.c.id == session_id)
        ).scalar()


def kept(
    engine: Engine, session_id: str | None, sport: str | None, slot: str | None
) -> tuple[str | None, str | None]:
    """The sport and slot of a write to a stored session: what it leaves out (``None``) stays
    as it is, and an empty text clears it (an undo). With another sport the old slot no longer
    says what the session is."""
    if not session_id or (sport is not None and slot is not None):
        return sport or None, slot or None
    with engine.connect() as conn:
        row = conn.execute(
            select(plan_session.c.sport, plan_session.c.slot).where(plan_session.c.id == session_id)
        ).first()
    if row is None:
        return sport or None, slot or None
    # An import keeps a sport it does not know as it came: compared, never refused here.
    same = sport is None or sport_types.lenient(sport) == sport_types.lenient(row.sport)
    if sport is None:
        sport = sport_types.known(row.sport)
    if slot is None and same:
        slot = row.slot
    return sport or None, slot or None


def session_ident(plan_id: str, day: date, slot: str | None, sport: str | None) -> str:
    """The id a new session gets: one per day and slot, else per day and sport."""
    return f"{plan_id}:{day.isoformat()}:{slot or (sport or 'session').lower()}"


def place(
    engine: Engine, plan_id: str, day: date, slot: str | None, sport: str | None
) -> tuple[str, str | None]:
    """The id for a new session on ``day``, and the status of the one stored there with it
    (``None``: free). An id keeps the day it was made for, so one that was moved to another
    day still has the id of this one: the new session gets the next, and that one stays."""
    base = ident = session_ident(plan_id, day, slot, sport_types.normalise(sport))
    number = 1
    with engine.connect() as conn:
        while True:
            row = conn.execute(
                select(plan_session.c.date, plan_session.c.status).where(plan_session.c.id == ident)
            ).first()
            if row is None or row.date == day:
                return ident, row.status if row else None
            number += 1
            ident = f"{base}-{number}"


def session_row(
    engine: Engine,
    *,
    plan_id: str,
    session_id: str | None,
    day: date,
    name: str,
    sport: str | None,
    description: str,
    slot: str | None = None,
    template: dict[str, Any] | None = None,
    layer: str | None = None,
    origin: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """The id and stored row of one planned session, checked as every plan write checks
    it: one sport vocabulary, steps understood, a valid Garmin block, complete on its own.
    ``layer`` ``season`` marks a session the season layer wrote (#229): beyond the plan
    horizon it is not copied to intervals.icu or delivered to Garmin yet."""
    from vibesynergy.query import workout_method

    workout_method.use_athlete_css(engine)  # a swim's planned time follows the athlete's CSS (#800)
    from vibesynergy.query import strength_fill

    # A weight VibeSynergy filled in before is worked out again, not taken for a hand edit (#963).
    description = strength_fill.restore(description, strength_fill.stored(engine, session_id))
    # One vocabulary (#232): intervals.icu's type, or a clear refusal with the allowed ones.
    sport = sport_types.normalise(sport)
    parsed = workout_model.parse_intervals(description)
    if parsed.unparsed:
        raise ValueError(f"steps not understood: {parsed.unparsed}")
    from vibesynergy.query import garmin_strength, gear_line, self_contained

    garmin_strength.check_description(description)  # a BlockError is a ValueError
    # A session of a delivered sport without its block or steps never reaches the watch:
    # refused with what to add, so a delivered workout is never lost silently (#445).
    garmin_strength.refuse_off_watch(sport or stored_sport(engine, session_id), description)
    # A reference to another session with nameless steps: nothing on the watch (#192).
    self_contained.refuse(description)
    ident = session_id or session_ident(plan_id, day, slot, sport)
    seconds, metres = workout_model.planned_totals(parsed.steps, swim=family(sport) == "swim")
    row: dict[str, Any] = {
        "date": day,
        "slot": slot,
        "sport": sport,
        "name": name,
        "duration_s": seconds,
        "distance_m": metres,
        "workout": {"steps": parsed.steps, "garmin_block": parsed.garmin_block},
        # The gear the steps name, as the first line of the notes, unless it is there (#112).
        "description": gear_line.add(parsed.intro, parsed.steps, sport),
        "status": "planned",
    }
    made = template or _recognised(engine, name, day, description)
    if made:
        row["workout"]["template"] = made
    if layer:
        row["workout"]["layer"] = layer
    if origin:
        # Who wrote it, when not by hand (``CONCEPT``: an AI session's concept plan, #382),
        # so the plan builder's merge does not take it for the athlete's own session.
        row["workout"]["origin"] = origin
    strength_fill.on_write(engine, day, row["workout"])
    # An exercise session is as long as its exercises take (#1111).
    row.update(strength_fill.timed(engine, row))
    return ident, row


def fixed_stamp(engine: Engine, session_id: str | None) -> dict[str, Any] | None:
    """The fixed-moment stamp of a stored session (``template.id == "fixed"``), so a write
    that only changes its workout (a RunSynergy group training) keeps the link to its moment
    and the session is not taken for a hand edit by the next replan (#763)."""
    if not session_id:
        return None
    with engine.connect() as conn:
        workout = conn.execute(
            select(plan_session.c.workout).where(plan_session.c.id == session_id)
        ).scalar()
    stamp = (workout or {}).get("template")
    return stamp if isinstance(stamp, dict) and stamp.get("id") == "fixed" else None


SEASON = "season"  # ``workout.layer`` of a session the season layer wrote (#229)
CONCEPT = "concept"  # ``workout.origin`` of a session written through a concept plan (#382)


def season_beyond(row: dict[str, Any], horizon_end: date) -> bool:
    """A session the season layer wrote, dated beyond the plan horizon: it stays in
    VibeSynergy until the horizon reaches it (no intervals.icu copy, no Garmin delivery)."""
    workout = row.get("workout") or {}
    return workout.get("layer") == SEASON and row["date"] > horizon_end


def _recognised(engine: Engine, name: str, day: date, description: str) -> dict | None:
    """The template the current workout method builds this exact text with, if any."""
    from vibesynergy.query import workout_method, workout_rerender

    try:
        return workout_rerender.recognise(name, day, description, [workout_method.load(engine)])
    except Exception:  # recognising must never block a plan write
        log.warning("recognising the template of %s failed", name, exc_info=True)
        return None


def _checks(engine: Engine, plan_id: str, ident: str, days: list[date], name: str | None) -> list:
    """Consistency layer 1 (#60) for one write: warnings, the write itself stands."""
    from vibesynergy.query import plan_lint

    try:
        return plan_lint.after_change(engine, plan_id, ident, days, changed_name=name)
    except Exception:  # a check must never undo or block a plan write
        log.warning("plan checks failed after %s", ident, exc_info=True)
        return []


def drift(engine: Engine, plan_id: str | None = None) -> list[dict[str, Any]]:
    """Sessions whose intervals.icu copy was changed outside VibeSynergy since the last sync."""
    plan_id = plan_id or current_plan_id(engine) or ""
    out = []
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_link.c.session_id, plan_link.c.fingerprint, icu_event)
            .join(icu_event, icu_event.c.id == plan_link.c.remote_id)
            .where(
                plan_link.c.target == "intervals",
                plan_link.c.session_id.like(f"{plan_id}:%"),
            )
        ).mappings()
        for r in rows:
            now = fingerprint(r["date"], r["name"], r["type"], _normalised(r["description"]))
            if r["fingerprint"] and now != r["fingerprint"]:
                out.append(
                    {
                        "session_id": r["session_id"],
                        "event_id": r["id"],
                        "name": r["name"],
                        # When and by whom, where intervals.icu says (#110).
                        "changed_at": r["updated"],
                        "writer": plan_conflict.icu_writer(r["raw"]),
                    }
                )
    return out


SKIPPED = "skipped"  # taken out of the plan; the mirror removes its intervals.icu copy


def _planned_session(conn: Any, plan_id: str, session_id: str) -> dict[str, Any]:
    row = (
        conn.execute(
            select(plan_session).where(
                plan_session.c.plan_id == plan_id, plan_session.c.id == session_id
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ValueError(f"no session {session_id!r} in plan {plan_id!r}")
    if row["status"] != "planned":
        raise ValueError(f"session {session_id!r} is {row['status']}, not planned")
    return dict(row)


def move_session(
    engine: Engine,
    *,
    session_id: str,
    day: date,
    reason: str,
    author: str,
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Move one planned session to another day; the mirror moves its copy."""
    plan_id = _required_plan(engine, plan_id)
    with engine.begin() as conn:
        row = _planned_session(conn, plan_id, session_id)
        if row["date"] == day:
            raise ValueError("the session is already on that day")
        n = _bump(
            conn, plan_id, author=author, reason=reason, summary={"move": [session_id, str(day)]}
        )
        conn.execute(
            update(plan_session).where(plan_session.c.id == session_id).values(date=day, version=n)
        )
        _feed_change(
            conn,
            author=author,
            reason=reason,
            day=day,
            version=n,
            session_id=session_id,
            change={
                "action": "session_move",
                "name": row["name"],
                "sport": row["sport"],
                "date": day.isoformat(),
                "from_date": row["date"].isoformat(),
            },
        )
    from vibesynergy.query import plan_lint

    checks = _checks(engine, plan_id, session_id, [row["date"], day], row["name"])
    return {
        "session_id": session_id,
        "date": day.isoformat(),
        "version": n,
        "checks": checks,
        "clashes": plan_lint.move_clashes(engine, plan_id, session_id, day),
    }


def skip_session(
    engine: Engine, *, session_id: str, reason: str, author: str, plan_id: str | None = None
) -> dict[str, Any]:
    """Take one planned session out of the plan; the mirror removes its copy."""
    plan_id = _required_plan(engine, plan_id)
    with engine.begin() as conn:
        row = _planned_session(conn, plan_id, session_id)
        n = _bump(conn, plan_id, author=author, reason=reason, summary={"skip": session_id})
        conn.execute(
            update(plan_session)
            .where(plan_session.c.id == session_id)
            .values(status=SKIPPED, version=n)
        )
        _feed_change(
            conn,
            author=author,
            reason=reason,
            day=row["date"],
            version=n,
            session_id=session_id,
            change={
                "action": "session_skip",
                "name": row["name"],
                "sport": row["sport"],
                "date": row["date"].isoformat(),
            },
        )
    checks = _checks(engine, plan_id, session_id, [row["date"]], row["name"])
    return {"session_id": session_id, "status": SKIPPED, "version": n, "checks": checks}


# Put a skipped session back (#330) ---------------------------------------------------------
# Why a skipped session cannot be put back, one line each. Fixed texts: the portal shows
# them translated (i18n), the MCP tool returns them as they are.
PUT_BACK_PAST = "The day is past: a session on a past day cannot be put back."
PUT_BACK_CHANGED = "The session changed after the skip, so it cannot be put back as it was."
PUT_BACK_REVISION = "A plan revision took this session out: undo that revision instead."
PUT_BACK_REPLACED = "Another session took its place on that day after the skip."
PUT_BACK_WHY = {
    "past": PUT_BACK_PAST,
    "changed": PUT_BACK_CHANGED,
    "revision": PUT_BACK_REVISION,
    "replaced": PUT_BACK_REPLACED,
}


def _skip_put_back(conn: Any, plan_id: str, row: dict[str, Any], last: Any) -> Any:
    """The skip that undoing a revision put back: the revision had planned the skipped session
    again, so after the undo (``last``, the version that wrote the row) it is skipped as it
    was before. None otherwise."""
    from vibesynergy.store.schema import plan_revision

    summary = (last or {}).get("summary")
    if not isinstance(summary, dict) or "revert" not in summary:
        return None
    revision = (
        conn.execute(select(plan_revision).where(plan_revision.c.id == summary["revert"]))
        .mappings()
        .first()
    )
    items = ((revision or {}).get("changes") or {}).get("sessions") or []
    before = next((i["before"] for i in items if i["id"] == row["id"]), None)
    if revision is None or not before or before.get("status") != SKIPPED:
        return None
    # Fine-tuning can have planned it again later than the revision itself did.
    until = max([revision["version"], *(t["version"] for t in revision["tuning"] or [])])
    skip = (
        conn.execute(
            select(plan_version)
            .where(
                plan_version.c.plan_id == plan_id,
                plan_version.c.n < until,
                plan_version.c.summary["skip"].as_string() == row["id"],
            )
            .order_by(plan_version.c.n.desc())
        )
        .mappings()
        .first()
    )
    if skip is None or _written_between(
        conn, plan_id, row["id"], skip["n"], until, besides=revision["id"]
    ):
        return None  # something else took it out after that skip
    return skip


def _written_between(
    conn: Any, plan_id: str, session_id: str, after: int, before: int, *, besides: int
) -> bool:
    """Whether a version between these two changed the session: the athlete's own edit, or a
    revision (other than ``besides``) that was not undone again before ``before``."""
    from vibesynergy.store.schema import plan_revision

    for said in conn.execute(
        select(plan_version.c.summary).where(
            plan_version.c.plan_id == plan_id,
            plan_version.c.n > after,
            plan_version.c.n < before,
        )
    ).scalars():
        said = said if isinstance(said, dict) else {}
        if session_id in (said.get("session"), said.get("put_back"), (said.get("move") or [""])[0]):
            return True
    revisions = conn.execute(
        select(plan_revision.c.changes).where(
            plan_revision.c.plan_id == plan_id,
            plan_revision.c.id != besides,
            plan_revision.c.version > after,
            plan_revision.c.version < before,
            plan_revision.c.reverted_version.is_(None)
            | (plan_revision.c.reverted_version > before),
        )
    ).scalars()
    return any(i["id"] == session_id for c in revisions for i in (c or {}).get("sessions") or [])


def put_back_check(
    conn: Any, plan_id: str, row: dict[str, Any], today: date
) -> tuple[dict[str, Any] | None, str | None]:
    """The plan version that skipped ``row`` and why it cannot be put back (a ``PUT_BACK_WHY``
    code), or ``None`` when it can.

    The skip only set the status, so the row is the session exactly as it was before; that
    holds while the row's version is still the skip's own. A later write to it (a revision,
    a change) or a session of the same sport added on that day since means it was replaced.
    """
    skip = (
        conn.execute(
            select(plan_version).where(
                plan_version.c.plan_id == plan_id, plan_version.c.n == row["version"]
            )
        )
        .mappings()
        .first()
    )
    skip = _skip_put_back(conn, plan_id, row, skip) or skip
    summary = (skip or {}).get("summary")
    summary = summary if isinstance(summary, dict) else {}
    if row["date"] < today:
        return skip, "past"
    if summary.get("skip") != row["id"]:
        return skip, "revision" if "revision" in summary or "revert" in summary else "changed"
    others = conn.execute(
        select(plan_session.c.sport, plan_session.c.version).where(
            _planned(plan_id),
            plan_session.c.date == row["date"],
            plan_session.c.id != row["id"],
            plan_session.c.version > (skip or row).get("n", row["version"]),
        )
    ).all()
    if any(family(o.sport) == family(row["sport"]) for o in others):
        return skip, "replaced"
    return skip, None


# Authors that write plan changes on their own: a sync, a builder or a mirror, never the
# athlete and never an AI coach on his word. A session one of them took out (#767) is a plan
# change like a revision's removal: it is no "skipped" session in the views.
SYSTEM_AUTHORS = frozenset({"runsynergy", "event_sync", "plan_builder", "VibeSynergy"})


def skipped_by_hand(skip: dict[str, Any] | None, session_id: str) -> bool:
    """Whether ``skip`` (the plan version that last wrote a skipped session) is a skip by the
    athlete or by an AI coach on his word (#767). A revision's removal (an event gone #752,
    a rebuild, a settings change), a sync's removal and a later write over the skip are not;
    they stay in the revision log and the plan history only. Decided from the version's own
    summary and author, so it holds for rows stored before this rule too."""
    summary = (skip or {}).get("summary")
    summary = summary if isinstance(summary, dict) else {}
    return summary.get("skip") == session_id and (skip or {}).get("author") not in SYSTEM_AUTHORS


def _superseded(conn: Any, plan_id: str, row: dict[str, Any]) -> bool:
    """A skipped session that is no skip by hand: a revision, a sync or a later change took
    it out or wrote over the skip (#739, #767)."""
    skip, why = put_back_check(conn, plan_id, row, date.min)
    return why is not None or not skipped_by_hand(skip, row["id"])


def put_back_session(
    engine: Engine,
    *,
    session_id: str,
    reason: str,
    author: str,
    today: date,
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Put a skipped session back in the plan exactly as it was before the skip (#330): same
    workout, same day. A new plan version and a "Plan change" on the coach feed, like the
    skip; the mirror copies it to intervals.icu again and Garmin delivery picks it up, as for
    any planned session. Refused, with a one-line reason, on a past day or when the session
    was changed or replaced since the skip."""
    plan_id = _required_plan(engine, plan_id)
    with engine.begin() as conn:
        found = (
            conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.id == session_id
                )
            )
            .mappings()
            .first()
        )
        if found is None:
            raise ValueError(f"no session {session_id!r} in plan {plan_id!r}")
        row = dict(found)
        if row["status"] != SKIPPED:
            raise ValueError(f"session {session_id!r} is {row['status']}, not skipped")
        _skip, why = put_back_check(conn, plan_id, row, today)
        if why:
            raise ValueError(PUT_BACK_WHY[why])
        n = _bump(conn, plan_id, author=author, reason=reason, summary={"put_back": session_id})
        conn.execute(
            update(plan_session)
            .where(plan_session.c.id == session_id)
            .values(status="planned", version=n)
        )
        _feed_change(
            conn,
            author=author,
            reason=reason,
            day=row["date"],
            version=n,
            session_id=session_id,
            change={
                "action": "session_put_back",
                "name": row["name"],
                "sport": row["sport"],
                "date": row["date"].isoformat(),
            },
        )
    checks = _checks(engine, plan_id, session_id, [row["date"]], row["name"])
    return {"session_id": session_id, "status": "planned", "version": n, "checks": checks}


def skipped_sessions(
    engine: Engine, start: date, end: date, today: date, plan_id: str | None = None
) -> list[dict[str, Any]]:
    """The skipped sessions between ``start`` and ``end`` of the plan VibeSynergy leads,
    for the portal's day and week views (#330): what was planned, who skipped it and
    whether it can be put back (``put_back``: ``available`` and, when not, ``why``, a
    ``PUT_BACK_WHY`` code). Only skips by the athlete or by an AI coach on his word count
    (#767): what a plan change took out (a revision, a gone event, a sync) is not listed;
    the revision log shows it."""
    plan_id = plan_id or leading_plan(engine)
    if not plan_id:
        return []
    from vibesynergy.query import workout_method

    workout_method.use_athlete_css(engine)
    out = []
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session)
            .where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.status == SKIPPED,
                plan_session.c.date.between(start, end),
            )
            .order_by(plan_session.c.date, plan_session.c.id)
        ).mappings()
        for found in rows:
            row = dict(found)
            skip, why = put_back_check(conn, plan_id, row, today)
            if not skipped_by_hand(skip, row["id"]):
                continue
            put_back: dict[str, Any] = {"available": why is None, "why": why}
            seconds, metres = row["duration_s"], row["distance_m"]
            if seconds is None and metres is None:
                seconds, metres = workout_model.planned_totals(
                    (row["workout"] or {}).get("steps") or [],
                    swim=family(row["sport"]) == "swim",
                )
            out.append(
                {
                    "session_id": row["id"],
                    "date": row["date"].isoformat(),
                    "title": row["name"],
                    "sport": row["sport"],
                    "duration_s": seconds,
                    "distance_m": metres,
                    "description": session_text(row),
                    "skipped_by": skip["author"] if skip else None,
                    "put_back": put_back,
                }
            )
    return out


# Week notes and weekly targets (COACH-5: they change together with the sessions) ----

TARGET_FIELDS = {"time_s": "time_target", "distance_m": "distance_target", "load": "load_target"}
_ICU_SPORT = {"run": "Run", "ride": "Ride", "swim": "Swim", "walk": "Walk"}


class PlanMoved(ValueError):
    """The plan changed between the check of a change and its write."""


_checked_at: ContextVar[int | None] = ContextVar("plan_checked_at", default=None)


def version_now(engine: Engine, plan_id: str | None) -> int:
    with engine.connect() as conn:
        query = select(plan.c.current_version).where(plan.c.id == plan_id)
        return int(conn.execute(query).scalar() or 0)


@contextmanager
def checked_at(version: int) -> Iterator[None]:
    """The first write inside happens only when the plan is still at ``version``, the one the
    caller's checks read; else ``PlanMoved`` and nothing is written."""
    token = _checked_at.set(version)
    try:
        yield
    finally:
        _checked_at.reset(token)


def hold(conn: Any, plan_id: str, read_at: int | None = None) -> None:
    """Keep every other writer out from here to the end of the transaction, whose first
    statement this must be: what is read after it is what is written over. Raise ``PlanMoved``
    when the plan changed since ``read_at``."""
    same = [] if read_at is None else [plan.c.current_version == read_at]
    kept = conn.execute(
        update(plan)
        .where(plan.c.id == plan_id, *same)
        .values(current_version=plan.c.current_version)
    ).rowcount
    if read_at is not None and not kept:
        raise PlanMoved("the plan changed in the meantime: nothing was changed")


def _bump(conn: Any, plan_id: str, *, author: str, reason: str, summary: dict[str, Any]) -> int:
    """A new plan version for one change; returns its number."""
    if not (reason or "").strip():
        raise ValueError("a reason is required")
    expected = _checked_at.get()
    same = [] if expected is None else [plan.c.current_version == expected]
    n = conn.execute(  # one statement: two changes at once never get the same number
        update(plan)
        .where(plan.c.id == plan_id, *same)
        .values(current_version=plan.c.current_version + 1)
        .returning(plan.c.current_version)
    ).scalar()
    if n is None:
        if conn.execute(select(plan.c.id).where(plan.c.id == plan_id)).first() is None:
            raise ValueError(f"no plan {plan_id!r}")
        raise PlanMoved("the plan changed in the meantime: nothing was changed")
    if expected is not None:
        _checked_at.set(None)
    conn.execute(
        insert(plan_version).values(
            plan_id=plan_id,
            n=n,
            created_at=utc_now(),
            author=author,
            reason=reason,
            summary=summary,
        )
    )
    return n


def renumbered(value: Any, by: int) -> Any:
    """Stored JSON about a plan with every week number (``week``) ``by`` higher."""
    if isinstance(value, list):
        return [renumbered(v, by) for v in value]
    if not isinstance(value, dict):
        return value
    return {
        k: v + by if k == "week" and type(v) is int else renumbered(v, by) for k, v in value.items()
    }


def begin_earlier(conn: Any, plan_id: str, by: int) -> None:
    """The plan begins ``by`` weeks earlier: week 1 is its new first week, and every week it
    holds counts on from there, in what earlier changes stored about them too (their undo and
    the athlete's own edits go by the number). Only a plan that has not begun can do that:
    nobody writes a week that has passed."""
    from vibesynergy.store.schema import plan_concept, plan_revision

    for table, column in ((plan_week, plan_week.c.n), (plan_target, plan_target.c.week)):
        where = table.c.plan_id == plan_id
        # In two steps: a number never meets the one of the week after it.
        conn.execute(update(table).where(where).values({column: -(column + by)}))
        conn.execute(update(table).where(where).values({column: -column}))
    start = conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
    if start is not None:
        first = start - timedelta(days=start.weekday(), weeks=by)
        conn.execute(update(plan).where(plan.c.id == plan_id).values(start=first))
    versions = select(plan_version.c.n, plan_version.c.summary)
    for n, said in conn.execute(versions.where(plan_version.c.plan_id == plan_id)).all():
        moved = renumbered(said, by)
        if isinstance(said, dict) and isinstance(goal := said.get("target"), list):
            moved["target"] = [goal[0] + by, *goal[1:]]
        if moved != said:
            conn.execute(
                update(plan_version)
                .where(plan_version.c.plan_id == plan_id, plan_version.c.n == n)
                .values(summary=moved)
            )
    revisions = select(plan_revision.c.id, plan_revision.c.changes)
    for ident, changes in conn.execute(revisions.where(plan_revision.c.plan_id == plan_id)).all():
        lists = {k: v for k, v in (changes or {}).items() if k != "sessions"}
        conn.execute(
            update(plan_revision)
            .where(plan_revision.c.id == ident)
            .values(changes={**(changes or {}), **renumbered(lists, by)})
        )
    concepts = select(plan_concept.c.id, plan_concept.c.snapshot)
    for ident, seen in conn.execute(concepts.where(plan_concept.c.plan_id == plan_id)).all():
        if seen:  # what the plan held when a concept was opened
            moved = {
                "weeks": [n + by for n in seen.get("weeks") or []],
                "targets": [[n + by, *rest] for n, *rest in seen.get("targets") or []],
            }
            conn.execute(
                update(plan_concept)
                .where(plan_concept.c.id == ident)
                .values(snapshot={**seen, **moved})
            )
    feed = select(coach_decision_log.c.id, coach_decision_log.c.meta)
    for ident, meta in conn.execute(feed.where(coach_decision_log.c.entry_type == "plan_change")):
        said = (meta or {}).get("plan")
        if isinstance(said, dict):
            conn.execute(
                update(coach_decision_log)
                .where(coach_decision_log.c.id == ident)
                .values(meta={**meta, "plan": renumbered(said, by)})
            )


def _ensure_week(conn: Any, plan_id: str, week: int, version: int) -> None:
    """Add the week when the plan does not have it yet. Its Monday follows from a week the
    plan already has, else from the plan's start (week 1 is the week of the first day)."""
    weeks = plan_week.c.plan_id == plan_id
    if conn.execute(select(plan_week.c.n).where(weeks, plan_week.c.n == week)).first():
        return
    if week < 1:
        raise ValueError("weeks count from 1")
    known = conn.execute(select(plan_week.c.n, plan_week.c.monday).where(weeks)).first()
    if known is None:
        start = conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
        if start is None:
            raise ValueError(f"plan {plan_id!r} has no start date to count weeks from")
        known = (1, start - timedelta(days=start.weekday()))
    monday = known[1] + timedelta(weeks=week - known[0])
    conn.execute(insert(plan_week).values(plan_id=plan_id, n=week, monday=monday, version=version))


def _week_monday(conn: Any, plan_id: str, week: int) -> date | None:
    return conn.execute(
        select(plan_week.c.monday).where(plan_week.c.plan_id == plan_id, plan_week.c.n == week)
    ).scalar()


def _feed_change(
    conn: Any,
    *,
    author: str,
    reason: str,
    day: date | None,
    version: int,
    change: dict[str, Any],
    session_id: str | None = None,
) -> None:
    """One "Plan change" on the coach feed for a change to VibeSynergy's own plan, with its
    reason and what changed (``meta.plan``). The mirror's copies to intervals.icu are not
    plan changes and never come here (#141)."""
    conn.execute(
        insert(coach_decision_log).values(
            subject_id=SUBJECT,
            at=utc_now(),
            kind="note",
            author=author or "user",
            entry_type="plan_change",
            for_date=day,
            plan_version_id=str(version),
            session_id=session_id,
            text=reason.strip()[:4000],
            meta={"action": f"plan.{change['action']}", "plan": change, "version": version},
        )
    )


WEEK_KINDS = ("load", "recovery", "taper", "race")  # ``training_plan.week_kind``
_PHASE_LIMIT = 40
_UNSET: Any = object()


def hours_label(hours: dict[str, float] | None) -> str | None:
    """``~6u``: a week's short hours label (the plan's own form) from its hours per sport."""
    total = sum((hours or {}).values())
    if not total:
        return None
    rounded = round(total * 4) / 4
    return f"~{rounded:g}u".replace(".", ",")


def week_fields(
    *,
    phase: Any = _UNSET,
    kind: Any = _UNSET,
    hours: Any = _UNSET,
    note: Any = _UNSET,
) -> dict[str, Any]:
    """The season-layer fields of a week, checked (#229). Only the ones given: ``None``
    clears a field. ``hours`` is the planned hours per sport; it also sets the label."""
    out: dict[str, Any] = {}
    if phase is not _UNSET:
        text = str(phase or "").strip()
        if len(text) > _PHASE_LIMIT:
            raise ValueError(f"a phase is at most {_PHASE_LIMIT} characters")
        out["phase"] = text or None
    if kind is not _UNSET:
        if kind not in (None, "", *WEEK_KINDS):
            raise ValueError(f"kind is one of {', '.join(WEEK_KINDS)}")
        out["kind"] = kind or None
    if hours is not _UNSET:
        if hours is not None and not isinstance(hours, dict):
            raise ValueError('hours are hours per sport, e.g. {"run": 3.5}')
        clean: dict[str, float] = {}
        for sport, value in (hours or {}).items():
            name = str(sport or "").strip().lower()
            if not name:
                raise ValueError("hours need a sport")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("hours are numbers")
            if not 0 <= value <= 40:
                raise ValueError("hours per sport are 0 to 40")
            if value:
                clean[name] = round(float(value), 2)
        out["hours"] = clean or None
        out["hours_label"] = hours_label(clean)
    if note is not _UNSET:
        out["note"] = (note or "").strip() or None
    return out


def target_values(values: Any) -> dict[str, float | None]:
    """One weekly target's values, checked: positive numbers, ``None`` for none."""
    if not isinstance(values, dict) or set(values) - set(TARGET_FIELDS):
        raise ValueError("a target has time_s, distance_m and/or load")
    out = {k: values.get(k) for k in TARGET_FIELDS}
    for value in out.values():
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0
        ):
            raise ValueError("targets are positive numbers")
    return out


def set_week(
    engine: Engine,
    *,
    week: int,
    reason: str,
    author: str,
    note: str | None = None,
    phase: Any = _UNSET,
    kind: Any = _UNSET,
    hours: Any = _UNSET,
    targets: dict[str, Any] | None = None,
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Set one plan week in one plan version: its note (the week's intent and structure),
    and the season layer (#229): phase, kind, planned hours per sport and weekly targets
    per sport (``{"run": {"time_s": 12600}}``; no values removes that target). Only what is
    given changes: ``note`` ``None`` keeps the note, ``""`` clears it. A week the plan does
    not have yet is added."""
    plan_id = _required_plan(engine, plan_id)
    fields = week_fields(
        phase=phase,
        kind=kind,
        hours=hours,
        **({} if note is None else {"note": note}),
    )
    goals = {
        str(sport).strip().lower(): target_values(values)
        for sport, values in (targets or {}).items()
    }
    if any(not sport for sport in goals):
        raise ValueError("a target needs a sport")
    if not fields and not goals:
        raise ValueError("nothing to change: give a note, phase, kind, hours or targets")
    with engine.begin() as conn:
        n = _bump(conn, plan_id, author=author, reason=reason, summary={"week": week})
        _ensure_week(conn, plan_id, week, n)
        conn.execute(
            update(plan_week)
            .where(plan_week.c.plan_id == plan_id, plan_week.c.n == week)
            .values(version=n, **fields)
        )
        key = (plan_target.c.plan_id == plan_id, plan_target.c.week == week)
        for sport, values in goals.items():
            conn.execute(delete(plan_target).where(*key, plan_target.c.sport == sport))
            if any(v is not None for v in values.values()):
                conn.execute(
                    insert(plan_target).values(
                        plan_id=plan_id, week=week, sport=sport, version=n, **values
                    )
                )
        season = sorted(k for k in fields if k not in ("note", "hours_label"))
        _feed_change(
            conn,
            author=author,
            reason=reason,
            day=_week_monday(conn, plan_id, week),
            version=n,
            change={
                "action": "week_note" if set(fields) == {"note"} and not goals else "week_set",
                "week": week,
                "fields": season + (["note"] if "note" in fields else []),
                "targets": sorted(goals),
            },
        )
    return {"week": week, "version": n, **{k: v for k, v in fields.items()}, "targets": goals}


def set_target(
    engine: Engine,
    *,
    week: int,
    sport: str,
    reason: str,
    author: str,
    time_s: float | None = None,
    distance_m: float | None = None,
    load: float | None = None,
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Set (or with no values remove) one weekly target for a sport; a week the plan does
    not have yet is added."""
    plan_id = _required_plan(engine, plan_id)
    sport = (sport or "").strip().lower()
    if not sport:
        raise ValueError("sport is required")
    values = {"time_s": time_s, "distance_m": distance_m, "load": load}
    if any(v is not None and v <= 0 for v in values.values()):
        raise ValueError("targets are positive numbers")
    with engine.begin() as conn:
        n = _bump(conn, plan_id, author=author, reason=reason, summary={"target": [week, sport]})
        _ensure_week(conn, plan_id, week, n)
        key = (plan_target.c.plan_id == plan_id, plan_target.c.week == week)
        conn.execute(delete(plan_target).where(*key, plan_target.c.sport == sport))
        if any(v is not None for v in values.values()):
            conn.execute(
                insert(plan_target).values(
                    plan_id=plan_id, week=week, sport=sport, version=n, **values
                )
            )
        _feed_change(
            conn,
            author=author,
            reason=reason,
            day=_week_monday(conn, plan_id, week),
            version=n,
            change={
                "action": "week_target",
                "week": week,
                "sport": sport,
                "removed": all(v is None for v in values.values()),
            },
        )
    return {"week": week, "sport": sport, "version": n, **values}


def week_title(week: dict[str, Any]) -> str:
    """``Wk 7 · Base 1 · race · ~6u``: the name of a week's note."""
    parts = (f"Wk {week['n']}", week["phase"], week["kind"], week["hours_label"])
    return " · ".join(x for x in parts if x)


def _icu_rows(conn: Any, plan_id: str, kind: str) -> dict[tuple, dict[str, Any]]:
    """intervals.icu notes (kind week) or targets by (week,) or (week, sport)."""
    out: dict[tuple, dict[str, Any]] = {}
    for row in conn.execute(
        select(icu_event).where(icu_event.c.external_id.like(f"{plan_id}:{kind}:%"))
    ).mappings():
        n = _week_number(row["external_id"], plan_id, kind)
        if n is None:
            continue
        parts = row["external_id"].split(":")
        key = (n, parts[3]) if kind == "target" and len(parts) > 3 else (n,)
        out[key] = dict(row)
    return out


WEEK_LINK = "intervals-week"  # ``plan_link.target`` of a week note's or target's copy (#229)


def _short(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _week_prints(
    kind: str, want: dict[str, Any], row: dict[str, Any] | None
) -> tuple[str, str | None]:
    """What the model wants for one week note or target (``fingerprint`` of its link) and
    what intervals.icu holds now (``remote_version``), each as a short hash. A note's name
    and text are hashed apart, so a note whose text alone changed keeps its name there."""
    if kind == "week":
        mine = f"{_short(want['name'])}:{_short(want['description'])}"
        if row is None:
            return mine, None
        name = (row.get("name") or "").strip()
        return mine, f"{_short(name)}:{_short((row.get('description') or '').strip())}"
    mine = _short(want)
    if row is None:
        return mine, None
    held = row.get("targets") or {}
    return mine, _short({k: held.get(k) for k in want})


def _week_links(conn: Any, plan_id: str) -> dict[str, Any]:
    return {
        r.session_id: r
        for r in conn.execute(
            select(plan_link).where(
                plan_link.c.target == WEEK_LINK, plan_link.c.session_id.like(f"{plan_id}:%")
            )
        )
    }


def _remember_week(conn: Any, external: str, remote_id: Any, mine: str, remote: str) -> None:
    conn.execute(
        delete(plan_link).where(plan_link.c.session_id == external, plan_link.c.target == WEEK_LINK)
    )
    conn.execute(
        insert(plan_link).values(
            session_id=external,
            target=WEEK_LINK,
            remote_id=None if remote_id is None else str(remote_id),
            remote_version=remote,
            fingerprint=mine,
            synced_at=utc_now(),
        )
    )


def _weeks_apart(row: dict[str, Any] | None, monday: date | None) -> int:
    """How many weeks a week note's or target's copy lies from its week in the plan."""
    if row is None or monday is None or row["date"] is None:
        return 0
    return (monday - (row["date"] - timedelta(days=row["date"].weekday()))).days // 7


def _moved(raw: dict[str, Any], weeks: int) -> dict[str, str]:
    """The date fields of an intervals.icu event ``weeks`` later."""
    if not weeks:
        return {}
    return {
        key: (datetime.fromisoformat(raw[key]) + timedelta(weeks=weeks)).isoformat()
        for key in ("start_date_local", "end_date_local")
        if raw.get(key)
    }


def _mirror_weeks(
    engine: Engine,
    client: Any,
    plan_id: str,
    *,
    dry_run: bool,
    author: str,
    run: str,
    stopped: bool = False,
) -> dict[str, list]:
    """Week notes and targets of the **whole season** (#229) whose intervals.icu copy
    differs from the model, in the same run as the sessions.

    Each copy remembers what the model wanted and what intervals.icu held after the last
    write (a ``plan_link`` row, target ``WEEK_LINK``). A copy that changed there while the
    model did not is another app's change: it is put back and counted in ``plan_conflict``
    like a session (``put_back``), and left alone while the mirror is held (``held``), so a
    put-back loop on the season's week notes cannot start. A copy that already matches is
    adopted without a write."""
    from vibesynergy.query import icu_plan
    from vibesynergy.query.icu_plan import version_token

    out: dict[str, list] = {
        "updated": [],
        "created": [],
        "errors": [],
        "put_back": [],
        "held": [],
    }
    with engine.connect() as conn:
        weeks = {
            r["n"]: dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id)
            ).mappings()
        }
        targets = [
            dict(r)
            for r in conn.execute(
                select(plan_target).where(plan_target.c.plan_id == plan_id)
            ).mappings()
        ]
        notes = _icu_rows(conn, plan_id, "week")
        goals = _icu_rows(conn, plan_id, "target")
        links = _week_links(conn, plan_id)
    # (external id, kind, cached copy, what the model wants there, how to create it)
    wanted: list[tuple[str, str, dict[str, Any] | None, dict[str, Any], dict[str, Any]]] = []
    for n, w in sorted(weeks.items()):
        note = (w["note"] or "").strip()
        row = notes.get((n,))
        if row is None and not note:
            continue  # a season week without a note yet (#229): no empty note there
        want = {"name": week_title(w), "description": note}
        wanted.append(
            (
                f"{plan_id}:week:{n:02d}",
                "week",
                row,
                want,
                {"category": "NOTE", **want, "day": w["monday"]},
            )
        )
    for t in targets:
        row = goals.get((t["week"], t["sport"]))
        want = {icu: t[mine] for mine, icu in TARGET_FIELDS.items() if t[mine] is not None}
        monday = weeks.get(t["week"], {}).get("monday")
        if row is None and monday is None:
            continue
        wanted.append(
            (
                f"{plan_id}:target:{t['week']:02d}:{t['sport']}",
                "target",
                row,
                want,
                {
                    "category": "TARGET",
                    "name": f"{t['sport'].capitalize()} target",
                    "sport": _ICU_SPORT.get(t["sport"], t["sport"].capitalize()),
                    "targets": want,
                    "day": monday,
                },
            )
        )
    adopt: list[tuple[str, Any, str, str]] = []
    for external, kind, row, want, create in wanted:
        mine, remote = _week_prints(kind, want, row)
        link = links.get(external)
        restoring = False
        # The plan began earlier since the copy was made: this number is another week now.
        apart = _weeks_apart(row, create["day"])
        if apart and stopped:
            out["held"].append(external)
            continue
        if row is not None and not apart:
            if kind == "week":
                same_text = (row["description"] or "").strip() == want["description"]
                same = same_text and (row["name"] or "").strip() == want["name"]
            else:
                same_text = same = all((row["targets"] or {}).get(k) == v for k, v in want.items())
            if link is None and same_text:
                # Copied before the links (or by an earlier run): adopt it as it is.
                adopt.append((external, row["id"], mine, remote or ""))
                continue
            if link is not None and link.fingerprint == mine:
                if link.remote_version == remote:
                    continue  # nothing changed on either side
                if same:
                    adopt.append((external, row["id"], mine, remote or ""))
                    continue
                # The model did not change, the copy did: another app's change (#110).
                if stopped:
                    out["held"].append(external)
                    continue
                restoring = True
                out["put_back"].append(
                    {
                        "item": external,
                        "name": want.get("name") or create["name"],
                        "changed_at": row.get("updated"),
                        "writer": plan_conflict.icu_writer(row.get("raw")),
                    }
                )
            elif same:
                adopt.append((external, row["id"], mine, remote or ""))
                continue
        if dry_run:
            out["updated" if row is not None else "created"].append(external)
            continue
        why = f"plan mirror: {external}"
        try:
            if row is not None:
                if kind == "week":
                    change = {"description": want["description"]}
                    # The name follows the week's phase, kind and hours once the model's
                    # title changed since the last copy, or on a put-back; a copy from
                    # before the links keeps its name.
                    retitled = link is not None and (
                        restoring or (link.fingerprint or "").split(":")[0] != mine.split(":")[0]
                    )
                    if retitled and (row["name"] or "").strip() != want["name"]:
                        change["name"] = want["name"]
                else:
                    change = want
                icu_plan.update_event(
                    engine,
                    client,
                    reason=why,
                    expected_version=version_token(row["updated"], row["raw"] or {}),
                    changes={**change, **_moved(row["raw"] or {}, apart)},
                    event_id=row["id"],
                    author=author,
                    mirror_run=run,
                )
                remote_id = row["id"]
                left = (
                    {**row, **change}
                    if kind == "week"
                    else {"targets": {**(row["targets"] or {}), **change}}
                )
                out["updated"].append(external)
            else:
                done = icu_plan.create_event(
                    engine,
                    client,
                    reason=why,
                    category=create["category"],
                    start_date=create["day"],
                    name=create["name"],
                    sport=create.get("sport"),
                    description=create.get("description"),
                    external_id=external,
                    for_week=True,
                    tags=[plan_id],
                    targets=create.get("targets"),
                    author=author,
                    mirror_run=run,
                )
                remote_id = done.get("event_id")
                left = {
                    "name": create["name"],
                    "description": create.get("description"),
                    "targets": create.get("targets"),
                }
                out["created"].append(external)
        except Exception as exc:  # one failed week must not stop the others
            out["errors"].append({"session_id": external, "error": str(exc)[:300]})
            if restoring:
                out["put_back"].pop()
            continue
        _mine, now = _week_prints(kind, want, left)
        with engine.begin() as conn:
            _remember_week(conn, external, remote_id, mine, now or "")
    if adopt and not dry_run:
        with engine.begin() as conn:
            for external, remote_id, mine, remote in adopt:
                _remember_week(conn, external, remote_id, mine, remote)
    return out


def _mirror_skipped(
    engine: Engine,
    client: Any,
    plan_id: str,
    *,
    dry_run: bool,
    author: str,
    run: str,
    beyond: Collection[str] = (),
) -> list[str]:
    """Delete the intervals.icu copy of each skipped session that still has one, and of each
    session in ``beyond``: published once, then moved past the plan horizon (#311). Its copy
    would stay on its old date (and reach the watch); it is made again when the horizon
    reaches the session."""
    from vibesynergy.query import icu_plan
    from vibesynergy.query.icu_plan import version_token

    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.id, plan_link.c.remote_id, icu_event.c.updated, icu_event.c.raw)
            .join(plan_link, plan_link.c.session_id == plan_session.c.id)
            .join(icu_event, icu_event.c.id == plan_link.c.remote_id, isouter=True)
            .where(
                plan_session.c.plan_id == plan_id,
                or_(plan_session.c.status == SKIPPED, plan_session.c.id.in_(list(beyond))),
                plan_link.c.target == "intervals",
            )
        ).all()
    removed = []
    for session_id, remote_id, updated, raw in rows:
        if dry_run:
            removed.append(session_id)
            continue
        why = "beyond the plan horizon" if session_id in beyond else "skipped"
        if raw is not None:  # still in the cache: delete it there
            try:
                icu_plan.delete_event(
                    engine,
                    client,
                    reason=f"plan mirror: {session_id} {why}",
                    expected_version=version_token(updated, raw or {}),
                    event_id=remote_id,
                    author=author,
                    mirror_run=run,
                )
            except Exception as exc:  # retried on the next run
                log.warning("could not remove %s from intervals.icu: %s", session_id, exc)
                continue
        with engine.begin() as conn:
            conn.execute(
                delete(plan_link).where(
                    plan_link.c.session_id == session_id, plan_link.c.target == "intervals"
                )
            )
        removed.append(session_id)
    return removed


def _link_session(conn: Any, session_id: str, remote_id: str, version: str | None, fp: str) -> None:
    """The session's link to its intervals.icu copy, replacing an older one."""
    conn.execute(
        delete(plan_link).where(
            plan_link.c.session_id == session_id, plan_link.c.target == "intervals"
        )
    )
    conn.execute(
        insert(plan_link).values(
            session_id=session_id,
            target="intervals",
            remote_id=remote_id,
            remote_version=version,
            fingerprint=fp,
            synced_at=utc_now(),
        )
    )


MIRROR_AUTHOR = "VibeSynergy"  # who the mirror's copies are written as
COPY_FAILED = "mirror.failed"  # the audit action of a session intervals.icu did not take


def _copy_failed(
    engine: Engine, session: dict[str, Any], link: Any, error: str, *, author: str, run: str
) -> None:
    """A session intervals.icu did not take (#232): a log warning every time, and the reason on
    its link (``last_error``, Settings → Connections → intervals.icu) with an audit row when
    the reason is new. A session without a copy gets a link without a remote id; the next
    run tries again, and a copy that succeeds replaces the link and clears the reason."""
    log.warning(
        "plan mirror: %s (%s) not copied to intervals.icu: %s",
        session["id"],
        session.get("sport"),
        error,
    )
    with engine.begin() as conn:
        if link is not None and link.last_error == error:
            return
        if link is not None:
            conn.execute(
                update(plan_link)
                .where(plan_link.c.session_id == session["id"], plan_link.c.target == "intervals")
                .values(last_error=error)
            )
        else:
            conn.execute(
                insert(plan_link).values(
                    session_id=session["id"], target="intervals", last_error=error
                )
            )
        conn.execute(
            insert(audit_log).values(
                at=utc_now(),
                actor="plan",
                action=COPY_FAILED,
                detail={
                    "reason": "plan mirror: intervals.icu did not take the session",
                    "session_id": session["id"],
                    "name": session.get("name"),
                    "sport": session.get("sport"),
                    "date": session["date"].isoformat(),
                    "error": error,
                    "mirror_run": run,
                },
                author=author,
                scope="plan.write",
                target=str(session["id"])[:200],
                outcome="error",
            )
        )


def copy_errors(engine: Engine, plan_id: str | None = None) -> list[dict[str, Any]]:
    """Planned sessions that intervals.icu did not take at the last try, with the reason
    (Settings → Connections → intervals.icu and the horizon guard, #232)."""
    plan_id = plan_id or current_plan_id(engine)
    if not plan_id:
        return []
    with engine.connect() as conn:
        rows = conn.execute(
            select(
                plan_session.c.id,
                plan_session.c.date,
                plan_session.c.name,
                plan_session.c.sport,
                plan_link.c.last_error,
            )
            .join(plan_link, plan_link.c.session_id == plan_session.c.id)
            .where(
                _planned(plan_id),
                plan_link.c.target == "intervals",
                plan_link.c.last_error.is_not(None),
            )
            .order_by(plan_session.c.date, plan_session.c.id)
        ).all()
    return [
        {
            "session_id": r.id,
            "date": r.date.isoformat(),
            "name": r.name,
            "sport": r.sport,
            "error": r.last_error,
        }
        for r in rows
    ]


def mirror(
    engine: Engine,
    client: Any,
    *,
    plan_id: str | None = None,
    dry_run: bool = False,
    author: str = MIRROR_AUTHOR,
    run: str | None = None,
    rules: plan_conflict.Limits | None = None,
    horizon_end: date | None = None,
) -> dict[str, Any]:
    """One-way: write every session, week note and weekly target whose intervals.icu copy
    differs from the model. A session the season layer wrote (#229) is copied once the plan
    horizon (last day ``horizon_end``, default the default horizon from today) reaches it;
    until then it is left out (``later``). The copies are audit rows (``mirror_run`` names
    this run), not plan changes on the coach feed (#141): see ``last_copy``.

    A session another app changed there is put back (``put_back``) and noted in
    ``plan_conflict`` (#110); while that mirror is held, it is left as it is (``held``)."""
    plan_id = _required_plan(engine, plan_id)
    from vibesynergy.query import icu_plan

    run = run or utc_now().isoformat(timespec="microseconds")

    result: dict[str, Any] = {
        "created": [],
        "updated": [],
        "removed": [],
        "unchanged": 0,
        "errors": [],
        "put_back": [],
        "held": [],
        "later": 0,
        "adopted": [],
    }
    if horizon_end is None:
        from vibesynergy.portal import prefs

        horizon_end = utc_now().date() + timedelta(days=prefs.HORIZON_DEFAULT - 1)
    outside = {d["session_id"]: d for d in drift(engine, plan_id)}
    drifted = set(outside)
    stopped = not dry_run and plan_conflict.held(engine, plan_conflict.INTERVALS)
    put_back: list[dict[str, Any]] = []
    with engine.connect() as conn:
        sessions = [
            dict(r)
            for r in conn.execute(
                select(plan_session).where(
                    plan_session.c.plan_id == plan_id, plan_session.c.status == "planned"
                )
            ).mappings()
        ]
        links = {
            r.session_id: r
            for r in conn.execute(select(plan_link).where(plan_link.c.target == "intervals"))
        }
        # Which linked copies are still in the cache, and the copies a run made before it
        # could store their link (#312).
        linked = [r.remote_id for r in links.values() if r.remote_id]
        cached = set(
            conn.execute(select(icu_event.c.id).where(icu_event.c.id.in_(linked))).scalars()
        )
        unlinked: dict[str, list[dict[str, Any]]] = {}
        for r in conn.execute(
            select(icu_event).where(icu_event.c.external_id.in_([s["id"] for s in sessions]))
        ).mappings():
            unlinked.setdefault(r["external_id"], []).append(dict(r))
    today = utc_now().date()
    beyond: list[str] = []
    for s in sessions:
        if season_beyond(s, horizon_end):
            # Only a session without a copy waits; one published before it moved past the
            # horizon has its copy removed below (#311).
            result["later"] += 1
            link = links.get(s["id"])
            if link is not None and link.remote_id:
                beyond.append(s["id"])
            continue
        text = session_text(s)
        fp = fingerprint(s["date"], s["name"], s["sport"], text)
        link = links.get(s["id"])
        remote_id = link.remote_id if link is not None and link.remote_id else None
        # A linked copy no longer in the cache was likely removed in intervals.icu (#312).
        # Past days drop out of the synced window, so only today and later are checked.
        missing = bool(remote_id and remote_id not in cached and s["date"] >= today)
        if remote_id is None and len(unlinked.get(s["id"], [])) == 1:
            # Made by a run that stopped before it stored the link (#312): adopt that copy
            # instead of creating a second one.
            row = unlinked[s["id"]][0]
            remote_id = str(row["id"])
            there = fingerprint(
                row["date"], row["name"], row["type"], _normalised(row["description"])
            )
            if there == fp:
                if not dry_run:
                    with engine.begin() as conn:
                        _link_session(
                            conn,
                            s["id"],
                            remote_id,
                            icu_plan.version_token(row["updated"], row["raw"] or {}),
                            fp,
                        )
                result["adopted"].append(s["id"])
                continue
        elif link and link.fingerprint == fp and s["id"] not in drifted and not missing:
            result["unchanged"] += 1
            continue
        # Only the other app's change, not one of VibeSynergy's own: a put-back (#110). A
        # copy removed there is one too.
        restoring = bool(link and link.fingerprint == fp and (s["id"] in drifted or missing))
        if restoring and stopped:
            result["held"].append(s["id"])
            continue
        if dry_run:
            result["updated" if remote_id and not missing else "created"].append(s["id"])
            continue
        why = f"plan mirror: {s['name']}"
        try:
            if missing and remote_id:
                if not icu_plan.gone(client, remote_id):
                    # Still there, only not in the cache yet: the next sync brings it back.
                    result["unchanged"] += 1
                    continue
                remote_id = None  # confirmed gone: create it again and link the new copy
            if remote_id:
                found = icu_plan.list_events(engine, s["date"], s["date"], "WORKOUT")
                current = next((e for e in found if e["event_id"] == remote_id), None)
                if current is None:  # moved: look it up by id across its old date
                    with engine.connect() as conn:
                        day = conn.execute(
                            select(icu_event.c.date).where(icu_event.c.id == remote_id)
                        ).scalar()
                    found = icu_plan.list_events(engine, day, day, "WORKOUT") if day else []
                    current = next((e for e in found if e["event_id"] == remote_id), None)
                if current is None:
                    raise RuntimeError("intervals.icu event not in the cache")
                done = icu_plan.update_event(
                    engine,
                    client,
                    reason=why,
                    expected_version=current["version"],
                    changes={
                        "name": s["name"],
                        "description": text,
                        "type": s["sport"],
                        "start_date_local": f"{s['date'].isoformat()}T00:00:00",
                    },
                    event_id=remote_id,
                    author=author,
                    mirror_run=run,
                )
                result["updated"].append(s["id"])
            else:
                done = icu_plan.create_event(
                    engine,
                    client,
                    reason=why,
                    category="WORKOUT",
                    start_date=s["date"],
                    name=s["name"],
                    sport=s["sport"],
                    description=text,
                    external_id=s["id"],
                    tags=[plan_id],
                    author=author,
                    mirror_run=run,
                )
                result["created"].append(s["id"])
            if restoring:
                found_out = outside.get(s["id"], {})
                put_back.append(
                    {
                        "item": s["id"],
                        "name": s["name"],
                        "changed_at": found_out.get("changed_at"),
                        "writer": found_out.get("writer"),
                    }
                )
        except Exception as exc:  # one failed session must not stop the others
            error = str(exc)[:300]
            result["errors"].append({"session_id": s["id"], "error": error})
            _copy_failed(engine, s, link, error, author=author, run=run)
            continue
        with engine.begin() as conn:
            _link_session(conn, s["id"], str(done.get("event_id")), done.get("version"), fp)
    result["removed"] = _mirror_skipped(
        engine, client, plan_id, dry_run=dry_run, author=author, run=run, beyond=beyond
    )
    weekly = _mirror_weeks(
        engine, client, plan_id, dry_run=dry_run, author=author, run=run, stopped=stopped
    )
    result["created"] += weekly["created"]
    result["updated"] += weekly["updated"]
    result["errors"] += weekly["errors"]
    result["held"] += weekly["held"]
    put_back += weekly["put_back"]
    result["drift"] = sorted(drifted)
    result["put_back"] = [p["item"] for p in put_back]
    if put_back:
        plan_conflict.record(engine, plan_conflict.INTERVALS, put_back, run=run, rules=rules)
    return result


def hours_details(engine: Engine, data_dir: Any, plan_id: str) -> dict[str, dict[str, Any]]:
    """Per week (Monday) the week's hours as separate fields (#679 P04), derived from the
    stored plan and the knowledge base; empty when the plan cannot be read that way."""
    from vibesynergy.query import plan_checks

    try:
        found = plan_checks.stored(engine, data_dir, plan_id=plan_id)
    except (LookupError, ValueError):
        return {}
    return {w["start"]: w["hours_detail"] for w in found.season["weeks"] if "hours_detail" in w}


def view(
    engine: Engine,
    start: date,
    end: date,
    plan_id: str | None = None,
    data_dir: Any = None,
    include_superseded: bool = False,
) -> dict[str, Any]:
    """Who leads, the version, and the sessions in the window with their step text.
    ``data_dir``: given, each week also carries ``hours_detail`` (``plan_week_hours``).
    A skipped session that a revision or a later change superseded is left out (#739), as
    is every one a revision, a sync or a gone event took out (#767); one the athlete or the
    AI coach skipped by hand stays, marked ``skipped``. ``include_superseded`` lists them
    all, marked ``superseded``."""
    plan_id = plan_id or current_plan_id(engine) or ""
    details = hours_details(engine, data_dir, plan_id) if data_dir is not None else {}
    last = last_planned_day(engine, plan_id, start)
    with engine.connect() as conn:
        row = conn.execute(select(plan).where(plan.c.id == plan_id)).mappings().first()
        sessions = [
            dict(r)
            for r in conn.execute(
                select(plan_session)
                .where(plan_session.c.plan_id == plan_id, plan_session.c.date.between(start, end))
                .order_by(plan_session.c.date, plan_session.c.id)
            ).mappings()
        ]
        superseded = {
            s["id"] for s in sessions if s["status"] == SKIPPED and _superseded(conn, plan_id, s)
        }
        if not include_superseded:
            sessions = [s for s in sessions if s["id"] not in superseded]
        weeks = [
            dict(r)
            for r in conn.execute(
                select(plan_week)
                .where(
                    plan_week.c.plan_id == plan_id,
                    plan_week.c.monday.between(start - timedelta(days=6), end),
                )
                .order_by(plan_week.c.n)
            ).mappings()
        ]
        targets = [
            dict(r)
            for r in conn.execute(
                select(plan_target).where(
                    plan_target.c.plan_id == plan_id,
                    plan_target.c.week.in_([w["n"] for w in weeks]),
                )
            ).mappings()
        ]
    from vibesynergy.query import strength_fill

    weights = strength_fill.origins(engine, plan_id, sessions)
    return {
        "plan_id": plan_id,
        # The last day with a planned session, also after the window (#991).
        "planned_through": last.isoformat() if last else None,
        # The weeks the window touches, with their note and targets (COACH-5).
        "weeks": [
            {
                "week": w["n"],
                "monday": w["monday"].isoformat(),
                "phase": w["phase"],
                "kind": w["kind"],
                "hours": w["hours_label"],
                # Planned hours per sport, the season layer (#229).
                "hours_by_sport": w["hours"],
                # Target, feasible range, counted and non-counting minutes, reason (#679).
                "hours_detail": details.get(w["monday"].isoformat()),
                "note": w["note"],
                "targets": [
                    {k: t[k] for k in ("sport", "time_s", "distance_m", "load")}
                    for t in targets
                    if t["week"] == w["n"]
                ],
            }
            for w in weeks
        ],
        "source": "vibesynergy",  # the only plan source (#111)
        "version": row["current_version"] if row else None,
        "sessions": [
            {
                "session_id": s["id"],
                "date": s["date"].isoformat(),
                "name": s["name"],
                "sport": s["sport"],
                "status": s["status"],
                **({"superseded": True} if s["id"] in superseded else {}),
                "description": session_text(s),
                **({"weights": weights[s["id"]]} if s["id"] in weights else {}),
            }
            for s in sessions
        ],
    }


# The model as the plan the readers use (step 4) -----------------------------------------------


def leading_plan(engine: Engine) -> str | None:
    """The current plan's id when VibeSynergy leads it, else None."""
    with engine.connect() as conn:
        row = conn.execute(
            select(plan.c.id, plan.c.status).order_by(plan.c.updated_at.desc()).limit(1)
        ).first()
    return row.id if row is not None and row.status == LEADING else None


def _planned(plan_id: str) -> Any:
    return and_(plan_session.c.plan_id == plan_id, plan_session.c.status == "planned")


def _planned_sessions(conn: Any, plan_id: str, start: date, end: date) -> list[dict[str, Any]]:
    """The planned sessions between ``start`` and ``end`` (a skipped one is out of the
    plan). One stored without its planned time or distance (written before ``set_session``
    kept them) gets them from its steps here."""
    out = []
    for row in conn.execute(
        select(plan_session)
        .where(_planned(plan_id), plan_session.c.date.between(start, end))
        .order_by(plan_session.c.date, plan_session.c.id)
    ).mappings():
        session = dict(row)
        if session["duration_s"] is None and session["distance_m"] is None:
            session["duration_s"], session["distance_m"] = workout_model.planned_totals(
                (session["workout"] or {}).get("steps") or [],
                swim=family(session["sport"]) == "swim",
            )
        out.append(session)
    return out


def week_rows(
    engine: Engine, plan_id: str, first: date | None = None, last: date | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The weeks whose Monday is in ``first``..``last`` (default: all) as note rows and
    target rows, shaped like the intervals.icu NOTE and TARGET events the readers know. A
    note row also has the week's ``number``, ``phase``, ``kind`` and ``hours_label``; a target
    row what strength is within it, and one left over is not there (``week_goals``)."""
    from vibesynergy.query import week_goals

    where = [plan_week.c.plan_id == plan_id]
    if first is not None:
        where.append(plan_week.c.monday >= first)
    if last is not None:
        where.append(plan_week.c.monday <= last)
    with engine.connect() as conn:
        weeks = [
            dict(r)
            for r in conn.execute(
                select(plan_week).where(*where).order_by(plan_week.c.n)
            ).mappings()
        ]
        goals = [
            dict(r)
            for r in conn.execute(
                select(plan_target)
                .where(
                    plan_target.c.plan_id == plan_id,
                    plan_target.c.week.in_([w["n"] for w in weeks]),
                )
                .order_by(plan_target.c.week, plan_target.c.sport)
            ).mappings()
        ]
    monday = {w["n"]: w["monday"] for w in weeks}
    read = week_goals.read(
        engine, plan_id, weeks, {(monday[t["week"]], t["sport"]): t for t in goals}
    )
    goals = list(read.values())
    notes = [
        {
            "id": f"{plan_id}:week:{w['n']:02d}",
            "date": w["monday"],
            "name": week_title(w),
            "description": w["note"],
            "number": w["n"],
            "phase": w["phase"],
            "kind": w["kind"],
            "hours_label": w["hours_label"],
            "hours": w["hours"],
        }
        for w in weeks
    ]
    targets = [
        {
            "id": f"{plan_id}:target:{t['week']:02d}:{t['sport']}",
            "date": monday[t["week"]],
            "name": None,  # the model has no title for a target: readers show its time
            "type": t["sport"],
            "targets": {icu: t[mine] for mine, icu in TARGET_FIELDS.items() if t[mine] is not None},
            **week_goals.within(t),
        }
        for t in goals
    ]
    return notes, targets


def layer_row(s: dict[str, Any], icu_id: str | None = None) -> dict[str, Any]:
    """A planned session as the plan layer gives it."""
    return {
        "id": s["id"],
        "date": s["date"],
        "name": s["name"],
        "type": s["sport"],
        "slot": s["slot"],
        "description": session_text(s),
        # The steps as data, for the structure check against the laps (#116).
        "steps": (s["workout"] or {}).get("steps") or [],
        "duration_s": s["duration_s"],
        "distance_m": s["distance_m"],
        "external_id": s["id"],
        "icu_id": icu_id,
    }


def sessions_between(engine: Engine, plan_id: str, start: date, end: date) -> list[dict[str, Any]]:
    """The stored rows of the planned sessions between ``start`` and ``end``."""
    with engine.connect() as conn:
        return _planned_sessions(conn, plan_id, start, end)


def plan_layer(engine: Engine, plan_id: str, start: date, end: date) -> dict[str, Any]:
    """The model's sessions, week notes and week targets between ``start`` and ``end``: the
    plan layer the calendar merge in ``plan.plan`` reads.

    ``workouts`` are the planned sessions (a skipped one is out of the plan) with their step
    text. ``icu_id`` is the id of a session's copy in intervals.icu, when it has one: the
    activity pairing uses it (Garmin delivery is keyed by the session, #232). Nothing of
    that copy is read: what it says in intervals.icu never changes the plan (#111).
    ``plan_start`` is the first day with a planned session.
    """

    with engine.connect() as conn:
        sessions = _planned_sessions(conn, plan_id, start, end)
        ids = [s["id"] for s in sessions]
        links = dict(
            conn.execute(
                select(plan_link.c.session_id, plan_link.c.remote_id).where(
                    plan_link.c.target == "intervals", plan_link.c.session_id.in_(ids)
                )
            ).all()
        )
        plan_start = conn.execute(
            select(func.min(plan_session.c.date)).where(_planned(plan_id))
        ).scalar()
    notes, targets = week_rows(engine, plan_id, start - timedelta(days=start.weekday()), end)
    return {
        "workouts": [layer_row(s, links.get(s["id"])) for s in sessions],
        "notes": notes,
        "targets": targets,
        "plan_start": plan_start,
    }


def delivery_rows(engine: Engine, start: date, end: date) -> list[Any]:
    """The plan's sessions between ``start`` and ``end``, for Garmin delivery and its check
    (``garmin_strength`` / ``garmin_endurance``).

    Keyed by the session's own id (#232): delivery reads VibeSynergy's plan, so a session
    reaches Garmin whether or not intervals.icu took its copy, or is set up at all.
    ``icu_id`` is that copy's id when there is one; nothing of the copy is read (#111).
    Without a plan VibeSynergy leads there is nothing to deliver.
    """
    from types import SimpleNamespace

    plan_id = leading_plan(engine)
    if not plan_id:
        return []
    from vibesynergy.portal import prefs

    # Garmin is horizon-only (#229): a season session is never delivered beyond the longest
    # horizon, whatever window a caller asks for (its callers pass the horizon itself).
    last = start + timedelta(days=prefs.HORIZON_MAX - 1)
    with engine.connect() as conn:
        sessions = [
            s for s in _planned_sessions(conn, plan_id, start, end) if not season_beyond(s, last)
        ]
        links = dict(
            conn.execute(
                select(plan_link.c.session_id, plan_link.c.remote_id).where(
                    plan_link.c.target == "intervals",
                    plan_link.c.session_id.in_([s["id"] for s in sessions]),
                    plan_link.c.remote_id.is_not(None),
                )
            ).all()
        )
    rows = [
        SimpleNamespace(
            id=str(s["id"]),
            date=s["date"],
            name=s["name"],
            description=session_text(s),
            type=s["sport"],
            external_id=s["id"],
            brick_part=s["slot"] if s.get("slot") in ("fiets", "loop") else None,
            icu_id=links.get(s["id"]),
            of_template=_of_template(s),
        )
        for s in sessions
    ]
    return sorted(rows, key=lambda r: (r.date, r.id))


def _of_template(session: dict[str, Any]) -> bool:
    """Whether a plan template made this session's workout (``template_season.MEASURED``)."""
    from vibesynergy.query import template_season

    stamp = (session.get("workout") or {}).get("template")
    return isinstance(stamp, dict) and isinstance(stamp.get(template_season.MEASURED), dict)


def planned_seconds(engine: Engine, plan_id: str, start: date, end: date) -> float:
    """Planned time of the sessions between ``start`` and ``end``."""
    with engine.connect() as conn:
        sessions = _planned_sessions(conn, plan_id, start, end)
    return float(sum(s["duration_s"] or 0 for s in sessions))


def last_planned_day(
    engine: Engine, plan_id: str, start: date, end: date | None = None
) -> date | None:
    """The last day from ``start`` on (up to ``end``) with a planned session."""
    where = [_planned(plan_id), plan_session.c.date >= start]
    if end is not None:
        where.append(plan_session.c.date <= end)
    with engine.connect() as conn:
        return conn.execute(select(func.max(plan_session.c.date)).where(*where)).scalar()


def first_planned_day(engine: Engine, plan_id: str, start: date) -> date | None:
    """The first day from ``start`` on with a planned session."""
    where = (_planned(plan_id), plan_session.c.date >= start)
    with engine.connect() as conn:
        return conn.execute(select(func.min(plan_session.c.date)).where(*where)).scalar()


def first_week(engine: Engine, plan_id: str) -> date | None:
    """The Monday of the plan's first week, else the day the plan starts."""
    with engine.connect() as conn:
        found = select(func.min(plan_week.c.monday)).where(plan_week.c.plan_id == plan_id)
        return (
            conn.execute(found).scalar()
            or conn.execute(select(plan.c.start).where(plan.c.id == plan_id)).scalar()
        )


def session_steps(engine: Engine, plan_id: str, start: date, end: date) -> dict[str, list]:
    """The steps of each planned session between ``start`` and ``end``, by session id."""
    sessions = sessions_between(engine, plan_id, start, end)
    return {s["id"]: (s["workout"] or {}).get("steps") or [] for s in sessions}


def changed_at(engine: Engine, session_ids: list[str]) -> dict[str, Any]:
    """When the plan last changed each session, by session id."""
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.id, plan_version.c.created_at)
            .join(
                plan_version,
                and_(
                    plan_version.c.plan_id == plan_session.c.plan_id,
                    plan_version.c.n == plan_session.c.version,
                ),
            )
            .where(plan_session.c.id.in_(session_ids))
        ).all()
    return {r.id: r.created_at for r in rows}


# Export: the plan as a table, readable without VibeSynergy ----------------------------

EXPORT_COLUMNS: list[str] = ["date", "week", "phase", "week_kind", "sport", "name", "workout"]


def export_rows(engine: Engine, plan_id: str | None = None) -> list[dict[str, Any]]:
    """Every week note and planned session, in date order: one row each. A week note's row
    is on the week's Monday with sport empty; a session's row carries its step text."""
    plan_id = plan_id or current_plan_id(engine) or ""
    with engine.connect() as conn:
        weeks = [
            dict(r)
            for r in conn.execute(
                select(plan_week).where(plan_week.c.plan_id == plan_id).order_by(plan_week.c.n)
            ).mappings()
        ]
        sessions = [
            dict(r)
            for r in conn.execute(
                select(plan_session)
                .where(plan_session.c.plan_id == plan_id, plan_session.c.status == "planned")
                .order_by(plan_session.c.date, plan_session.c.id)
            ).mappings()
        ]
    by_monday = {w["monday"]: w for w in weeks}

    def week_of(day: date) -> dict[str, Any]:
        return by_monday.get(day - timedelta(days=day.weekday()), {})

    rows = [
        {
            "date": w["monday"].isoformat(),
            "week": w["n"],
            "phase": w["phase"] or "",
            "week_kind": w["kind"] or "",
            "sport": "",
            "name": " · ".join(x for x in (f"Wk {w['n']}", w["hours_label"]) if x),
            "workout": w["note"] or "",
        }
        for w in weeks
    ]
    for s in sessions:
        w = week_of(s["date"])
        rows.append(
            {
                "date": s["date"].isoformat(),
                "week": w.get("n", ""),
                "phase": w.get("phase") or "",
                "week_kind": w.get("kind") or "",
                "sport": s["sport"] or "",
                "name": s["name"] or "",
                "workout": session_text(s, display=True),
            }
        )
    rows.sort(key=lambda r: (r["date"], r["sport"] != "", r["name"]))
    return rows


def export_csv(engine: Engine, plan_id: str | None = None) -> str:
    """The export as CSV with a byte-order mark, so Excel and Numbers read it as UTF-8."""
    import csv
    import io

    out = io.StringIO()
    out.write("﻿")
    writer = csv.DictWriter(out, fieldnames=EXPORT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(export_rows(engine, plan_id))
    return out.getvalue()
