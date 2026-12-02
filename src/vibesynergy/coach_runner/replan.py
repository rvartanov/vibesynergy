"""The replan trigger and the replan task (#229): when and how the season plan is revised.

**The trigger** (phase 1) compares a fingerprint like the advice inputs (``triggers``):
values, not ``updated_at``, so a rewrite of the same data is no change, and no write path
needs a hook (the portal, the MCP, an approved proposal, an import).

- ``races``: every race and event that is not over: date, end date, priority, distance,
  sport, kind and whether it is deleted (one short hash per race, so the change names it);
- ``settings``: the plan builder settings the athlete stored (``prefs`` ``plan_builder``:
  hours, rest days, fixed sessions, method, rhythm, taper weeks and the rest), one hash per
  setting;
- ``injury``: the injuries (kind ``injury``) that started: a new one is a change; one
  that ends is not;
- ``missed_week``: last week (Monday to Sunday) had planned sessions and no activity at
  all. A newly missed week is a change; the week rolling out of view is not;
- ``comments``: the athlete's comments on a plan revision that no replan run has read yet
  (phase 3): a new one is a change, so a comment gets a reaction;
- ``signals`` (#259): the KB triggers (``replan_triggers``): a partial week, a missed key
  session, unplanned extra load, an injury cleared, low readiness for days, a new threshold,
  fitness off the plan's curve, a B/C race result, the end of the season and the method's
  own triggers. Each new occurrence (key) is a change, named ``triggers`` with its data;
  which triggers exist, their thresholds and their action (tune, rerender, replan) come
  only from the KB. A trigger without its rule stays off and is named (``triggers_off``,
  audit ``replan.triggers_off``).
- ``moment`` (#275): an optional fixed moment ("soms") happens after all. The builder never
  plans it and holds nothing for it; when the athlete adopts its RunSynergy group training,
  the portal adds that day here (``queue_moment``) and queues the run at once, action
  ``tune``: the AI coach adjusts that one week (hard-day spacing by the method).

``check`` runs on every scheduler tick, next to the advice triggers (``schedule.due_runs``).
The first check stores the fingerprint and reports nothing. A change is logged, kept in the
runner's state (``STATE_DOC``: the fingerprint, when it was checked and the last change) and
written to the audit log (``replan.would_run``, or ``replan.pending`` once the task is on).

**Queueing** (phase 3). With ``[coach_runner] replan = true`` in config.toml (``enabled``;
**off by default**, so an install that does not switch it on only logs, as in phase 1), a
change is added to the pending changes in the state and ``due`` queues the task
**replan** ("Schema herzien") once nothing changed for ``DEBOUNCE`` (several race edits in a
few minutes give one replan), at most ``MAX_WAIT`` after the first change. Never two at once:
while a replan is queued or running, new changes wait for the next one. At most ``per_day``
replans a local day (``[coach_runner] replans_per_day``, default ``DEFAULT_PER_DAY``); like
every run, nothing is queued while the runner is off or over its monthly cap, or with the
task switched off in Coach → Settings. Its notice waits for the contact window
(``alerts._plan_revisions``).

**The task** (``prepare`` before the model's first turn, ``finish`` after a good run):

1. The cause and the first affected week from the pending changes (``cause_of``,
   ``first_affected``): a race or event added, changed or removed (with its name and
   priority), a settings change, an injury start, a missed week, a comment.
2. When the builder's own inputs changed (races, events, settings), ``plan_builder.apply``
   from that week: the one engine rebuilds the season layer from there and merges it with
   past days, agreements and hand edits, as one plan revision with the cause and its feed
   entry. That revision stands whatever the AI coach does next.
3. The AI coach then fine-tunes within the KB rules (prompt ``coach-prompt-replan``): it sees
   the revision (per-week before and after, flags, cause), the open comments and the
   athlete's context, and changes sessions, week notes, hours and targets with
   ``vibesynergy_revision_tune``. Those changes go **into the same revision** (``plan_revision.
   amend``): one entry, one notice, one undo. Without a builder revision (an injury, a
   missed week, a comment) its first change makes a new revision with the run's cause.
   No approval step (the athlete's decision of 01-12-2026).
4. The comments the run was shown are marked read; the AI coach's answers are stored with
   them.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from vibesynergy.core.timeutil import utc_now

log = logging.getLogger(__name__)

STATE_DOC = "replan_trigger"
ACTION = "replan.would_run"  # a change while the task is off (phase 1)
PENDING = "replan.pending"  # a change the task will follow
QUEUED = "replan.queued"  # the task was queued
TASK = "replan"
TRIGGER = "replan"
KINDS = ("races", "settings", "injury", "missed_week", "comments", "triggers", "moment")
OFF = "replan.triggers_off"  # the KB triggers that are off changed (named, #259)
# The race fields a revision depends on (#229); notes, links and the like are not.
RACE_FIELDS = ("date", "end_date", "priority", "distance_m", "sport", "kind")
DEBOUNCE = timedelta(minutes=5)
MAX_WAIT = timedelta(minutes=30)
DEFAULT_PER_DAY = 4
MAX_PER_DAY = 24
# The builder's own inputs: only these make it run again. An injury, a missed week or a
# comment is for the AI coach (the builder does not read them).
BUILDER_KINDS = frozenset({"races", "settings"})


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


# --- the switch and the limits ------------------------------------------------------------------


def _config(rt) -> dict[str, Any]:
    return getattr(getattr(rt, "settings", None), "coach_runner", None) or {}


def enabled(rt) -> bool:
    """``[coach_runner] replan`` in config.toml: off by default (#229 phase 3). Off, the
    trigger only logs, as in phase 1. Phase 5 switches it on after the first revision."""
    return _config(rt).get("replan") is True


def per_day(rt) -> int:
    """Replans per local day (``[coach_runner] replans_per_day``; 0 stops them)."""
    raw = _config(rt).get("replans_per_day", DEFAULT_PER_DAY)
    if isinstance(raw, bool) or not isinstance(raw, int):
        return DEFAULT_PER_DAY
    return max(0, min(MAX_PER_DAY, raw))


# --- the fingerprint -------------------------------------------------------------------------


def _race_rows(rt, today: date) -> list[dict[str, Any]]:
    from vibesynergy.store.schema import race

    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(race.c.id, race.c.name, race.c.deleted_at, *[race.c[k] for k in RACE_FIELDS])
                .where(func.coalesce(race.c.end_date, race.c.date) >= today)
                .order_by(race.c.date, race.c.id)
            ).mappings()
        ]


def _races(rows: list[dict[str, Any]]) -> dict[str, str]:
    """One hash per race or event that is not over yet (a deleted one included)."""
    return {
        row["id"]: _digest([*(row[k] for k in RACE_FIELDS), row["deleted_at"] is not None])
        for row in rows
    }


def _race_info(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """What the cause and the first affected week need of each race (not compared)."""
    return {
        row["id"]: {
            "date": row["date"].isoformat(),
            "priority": row["priority"],
            "kind": row["kind"],
            "deleted": row["deleted_at"] is not None,
        }
        for row in rows
    }


def _settings(rt) -> dict[str, str]:
    """One hash per stored plan builder setting."""
    from vibesynergy.portal import prefs

    data_dir = getattr(getattr(rt, "settings", None), "data_dir", None)
    stored = prefs.load(data_dir).get("plan_builder") if data_dir is not None else None
    return {key: _digest(value) for key, value in (stored or {}).items()}


def _injuries(rt) -> list[str]:
    """The injuries that started (kind ``injury``), as ``id@onset``."""
    from vibesynergy.store.schema import injury

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(injury.c.id, injury.c.onset)
            .where(injury.c.kind == "injury")
            .order_by(injury.c.onset, injury.c.id)
        ).all()
    return [f"{ident}@{onset.isoformat()}" for ident, onset in rows]


def _missed_week(rt, today: date) -> str | None:
    """Last week's Monday when that week had planned sessions and no activity at all."""
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import activity_unified, plan_session

    own = plan_model.leading_plan(rt.engine)
    if own is None:
        return None
    monday = today - timedelta(days=today.weekday() + 7)
    sunday = monday + timedelta(days=6)
    with rt.engine.connect() as conn:
        planned = conn.scalar(
            select(func.count()).where(
                plan_session.c.plan_id == own,
                plan_session.c.status == "planned",
                plan_session.c.date.between(monday, sunday),
            )
        )
        done = conn.scalar(
            select(func.count()).where(activity_unified.c.local_date.between(monday, sunday))
        )
    return monday.isoformat() if planned and not done else None


def _comments(rt) -> list[int]:
    """The athlete's comments on a revision that no replan run read yet."""
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import plan_revision

    found = plan_revision.open_comments(rt.engine, exclude_author=RUNNER_AUTHOR, limit=200)
    return sorted(int(c["id"]) for c in found)


def _signals(rt, today: date, previous: Any, now: datetime | None) -> dict[str, Any]:
    """The KB triggers' keys (#259); a failure leaves the previous ones standing."""
    from vibesynergy.coach_runner import replan_triggers

    before = previous if isinstance(previous, dict) else None
    try:
        return replan_triggers.signals(rt, today, before, now)
    except Exception:  # never stops the other inputs
        log.exception("reading the replan triggers failed")
        return before or {"on": {}, "off": []}


def fingerprint(
    rt, today: date, *, previous: dict[str, Any] | None = None, now: datetime | None = None
) -> dict[str, Any]:
    rows = _race_rows(rt, today)
    return {
        "races": _races(rows),
        "race_info": _race_info(rows),
        "settings": _settings(rt),
        "injury": _injuries(rt),
        "missed_week": _missed_week(rt, today),
        "comments": _comments(rt),
        "signals": _signals(rt, today, (previous or {}).get("signals"), now),
    }


def _keyed(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    out = {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "changed": sorted(k for k in set(before) & set(after) if before[k] != after[k]),
    }
    return {k: v for k, v in out.items() if v}


def changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """What changed that a revision would follow, per kind (empty: nothing)."""
    out: dict[str, Any] = {}
    races = _keyed(before.get("races") or {}, after["races"])
    # A race that is over leaves the fingerprint; that is no change to the plan ahead.
    races.pop("removed", None)
    if races:
        out["races"] = races
    settings = _keyed(before.get("settings") or {}, after["settings"])
    if settings:
        out["settings"] = settings
    started = sorted(set(after["injury"]) - set(before.get("injury") or []))
    if started:
        out["injury"] = {"started": started}
    missed = after["missed_week"]
    if missed is not None and missed != before.get("missed_week"):
        out["missed_week"] = {"monday": missed}
    # Only a new comment counts; one that a replan run read leaves the list (no change).
    new = sorted(set(after.get("comments") or []) - set(before.get("comments") or []))
    if new:
        out["comments"] = {"new": new}
    fired = _fired(before, after)
    if fired:
        out["triggers"] = {"fired": sorted(fired)}
    return out


def _fired(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The KB triggers that fired (#259): a new key of a trigger that was there before."""
    from vibesynergy.coach_runner import replan_triggers

    if "signals" not in before:
        return {}  # the first check with the triggers: only the baseline
    return replan_triggers.fired(before.get("signals"), after.get("signals") or {})


def _off_ids(fp: dict[str, Any] | None) -> list[str]:
    return [o["id"] for o in ((fp or {}).get("signals") or {}).get("off") or []]


def _merge(pending: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    """Changes still waiting for a replan, with new ones added (lists joined)."""
    out = json.loads(json.dumps(pending or {}))
    for kind, value in found.items():
        mine = out.setdefault(kind, {})
        for key, item in value.items():
            if isinstance(item, list):
                mine[key] = sorted({*(mine.get(key) or []), *item}, key=str)
            else:
                mine[key] = item
    return out


def check(rt, now: datetime | None = None) -> dict[str, Any] | None:
    """Compare the fingerprint with the stored one; log and record a change. Returns the
    changes (None when there were none, or on the first check). With the task on, a change
    is added to the pending changes that ``due`` queues."""
    from vibesynergy.coach_runner import runner
    from vibesynergy.coach_runner import settings as runner_settings

    now = now or utc_now()
    today = now.astimezone(runner.zone(rt)).date()
    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    stored = doc.get("fingerprint")
    known = stored if isinstance(stored, dict) else None
    current = fingerprint(rt, today, previous=known, now=now)
    found = changes(known, current) if known is not None else {}
    if stored == current:
        return None
    if _off_ids(known) != _off_ids(current):
        # A trigger without its KB rule stays off and is named (#259).
        off = (current.get("signals") or {}).get("off") or []
        doc["triggers_off"] = off
        _audit(rt, now, OFF, {"off": off})
    doc["fingerprint"] = current
    doc["checked_at"] = now.isoformat()
    info = _fired(known, current) if known is not None else {}
    if found:
        doc["last"] = {"at": now.isoformat(), "changes": found}
        on = enabled(rt)
        if on:
            waiting = dict(doc.get("pending") or {})
            # The races as they were before this change: the first affected week needs
            # a moved race's old date too.
            before = dict(waiting.get("race_before") or {})
            for ident, info in ((stored or {}).get("race_info") or {}).items():
                before.setdefault(ident, info)
            doc["pending"] = {
                "changes": _merge(waiting.get("changes") or {}, found),
                "race_before": before,
                "trigger_info": {**(waiting.get("trigger_info") or {}), **info},
                "first": waiting.get("first") or now.isoformat(),
                "last": now.isoformat(),
            }
            log.info("replan pending: %s", found)
        else:
            log.info("replan would run (the replan task is off): %s", found)
        detail: dict[str, Any] = {"changes": found, "kinds": sorted(found)}
        if info:
            detail["triggers"] = info  # the trigger, its rule's article and its data
        _audit(rt, now, PENDING if on else ACTION, detail)
    store.set(STATE_DOC, doc)
    return found or None


def _audit(rt, now: datetime, action: str, detail: dict[str, Any]) -> None:
    from vibesynergy.store.schema import audit_log

    with rt.engine.begin() as conn:
        conn.execute(
            audit_log.insert().values(
                at=now,
                actor="coach_runner",
                action=action,
                target="plan",
                outcome="logged",
                detail={**detail, "queued": action == QUEUED},
            )
        )


def state(rt) -> dict[str, Any]:
    """The stored fingerprint, when it was last checked, the last change and what waits."""
    from vibesynergy.coach_runner import settings as runner_settings

    return dict(runner_settings.store(rt).get(STATE_DOC) or {})


# --- queueing --------------------------------------------------------------------------------


def busy(rt) -> bool:
    """A replan is queued or running: never two at once."""
    from vibesynergy.coach_runner import schedule
    from vibesynergy.store.schema import job as job_table

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table.c.payload).where(
                job_table.c.kind == schedule.JOB, job_table.c.status.in_(("queued", "running"))
            )
        ).scalars()
        return any(isinstance(p, dict) and p.get("job") == TASK for p in rows)


def runs_today(rt, now: datetime) -> int:
    from vibesynergy.coach_runner import runner, triggers
    from vibesynergy.store.schema import coach_run

    start = triggers.day_start(rt, now.astimezone(runner.zone(rt)).date())
    with rt.engine.connect() as conn:
        return int(
            conn.scalar(
                select(func.count()).where(coach_run.c.job == TASK, coach_run.c.started_at >= start)
            )
            or 0
        )


def run_key(pending: dict[str, Any]) -> str:
    """One run per batch of changes: the same batch is never queued twice."""
    return f"replan-{_digest([pending.get('changes'), pending.get('first')])}"


def due(rt, cfg, now: datetime | None = None) -> dict[str, Any] | None:
    """The replan to queue now, if any (the scheduler, every tick; ``check`` first). The
    state is only read here, so asking twice in one tick gives the same answer; the run
    clears the pending changes it takes (``prepare``)."""
    from vibesynergy.coach_runner import runner

    now = now or utc_now()
    try:
        check(rt, now)
    except Exception:  # a failure here never stops the other runs
        log.exception("checking the replan fingerprint failed")
        return None
    if not enabled(rt) or (cfg.tasks.get(TASK) or {}).get("on") is False:
        return None
    pending = state(rt).get("pending")
    if not isinstance(pending, dict) or not pending.get("changes"):
        return None
    quiet = now - datetime.fromisoformat(pending["last"]) >= DEBOUNCE
    waited = now - datetime.fromisoformat(pending["first"]) >= MAX_WAIT
    # A change carried out on purpose (the athlete's Doorvoeren, or a change he asked the
    # AI coach for, #245) skips the quiet wait: the plan follows it at once.
    if not (quiet or waited or pending.get("now")):
        return None
    if busy(rt) or runs_today(rt, now) >= per_day(rt):
        return None  # waits for the running replan, or for tomorrow
    key = run_key(pending)
    if runner.get_run(rt, TASK, key) is not None:
        return None
    return {
        "job": TASK,
        "run_key": key,
        "for_date": now.astimezone(runner.zone(rt)).date().isoformat(),
        "trigger": TRIGGER,
        "payload": {
            "changes": pending["changes"],
            "race_before": pending.get("race_before") or {},
            "trigger_info": pending.get("trigger_info") or {},
            # The revision the change already made at once (#245): the AI coach tunes it.
            "revisions": pending.get("revisions") or [],
            "requests": pending.get("requests") or [],
        },
    }


def queue_now(
    rt,
    *,
    revision: int | None = None,
    request: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Queue the replan for a change carried out on purpose, without the quiet wait (#245):
    the athlete's Doorvoeren in the portal, or a change he asked the AI coach for. The
    change itself is already saved and the builder's revision (``revision``) applied; the
    replan lets the AI coach fine-tune that same revision. ``request``: the athlete's words,
    for the run. Returns ``{"queued", "job_id"?, "why"?}``; ``why`` says why nothing was
    queued (the task is off, nothing changed, a replan is busy or the day's limit is hit:
    then it follows by the usual rules)."""
    from vibesynergy.coach_runner import runner, schedule
    from vibesynergy.coach_runner import settings as runner_settings

    now = now or utc_now()
    try:
        check(rt, now)
    except Exception:  # never fails the change itself
        log.exception("checking the replan fingerprint failed")
        return {"queued": False, "why": "error"}
    if not enabled(rt):
        return {"queued": False, "why": "off"}
    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    pending = doc.get("pending")
    if not isinstance(pending, dict) or not pending.get("changes"):
        return {"queued": False, "why": "no_change"}
    pending = dict(pending)
    pending["now"] = True
    if revision:
        pending["revisions"] = sorted({*(pending.get("revisions") or []), int(revision)})
    if request:
        pending["requests"] = [*(pending.get("requests") or []), request[:1000]][-5:]
    doc["pending"] = pending
    store.set(STATE_DOC, doc)
    cfg = schedule._active(rt)  # pyright: ignore[reportPrivateUsage]
    if cfg is None or runner.over_budget(rt, cfg, now):
        return {"queued": False, "why": "runner_off"}
    item = due(rt, cfg, now)
    if item is None:
        return {"queued": False, "why": "waits"}
    job_id = schedule.enqueue_item(rt, item)
    if job_id:
        queued(rt, item, job_id, now)
    return {"queued": bool(job_id), "job_id": job_id}


def queue_moment(rt, *, day: date, name: str, now: datetime | None = None) -> dict[str, Any]:
    """An optional fixed moment happens after all (#275): the athlete adopted its group
    training on ``day``. The change ``moment`` (the day with the session's name) joins the
    pending changes and the run is queued at once (``queue_now``); the AI coach tunes that
    one week. With the task off it is only logged, like every change."""
    from vibesynergy.coach_runner import settings as runner_settings

    now = now or utc_now()
    # One text per moment, "day name": the pending lists are merged and sorted (``_merge``).
    found = {"moment": {"happened": [f"{day.isoformat()} {name}".strip()]}}
    if not enabled(rt):
        _audit(rt, now, ACTION, {"changes": found, "kinds": ["moment"]})
        return {"queued": False, "why": "off"}
    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    waiting = dict(doc.get("pending") or {})
    doc["pending"] = {
        **waiting,
        "changes": _merge(waiting.get("changes") or {}, found),
        "first": waiting.get("first") or now.isoformat(),
        "last": now.isoformat(),
    }
    doc["last"] = {"at": now.isoformat(), "changes": found}
    store.set(STATE_DOC, doc)
    _audit(rt, now, PENDING, {"changes": found, "kinds": ["moment"]})
    return queue_now(rt, now=now)


def queued(rt, item: dict[str, Any], job_id: int, now: datetime | None = None) -> None:
    """Write down that a replan was queued (audit)."""
    _audit(
        rt,
        now or utc_now(),
        QUEUED,
        {
            "run_key": item["run_key"],
            "job_id": job_id,
            "changes": (item.get("payload") or {}).get("changes"),
        },
    )


# --- the cause and the first affected week -----------------------------------------------------


def _race_now(rt, ident: str) -> dict[str, Any] | None:
    from vibesynergy.store.schema import race

    with rt.engine.connect() as conn:
        row = conn.execute(select(race).where(race.c.id == ident)).mappings().first()
    return dict(row) if row else None


def _new_sport(rt, row: dict[str, Any]) -> str | None:
    """The race's or event's sport when the plan does not train it yet (#259, #254)."""
    from vibesynergy.coach_runner import replan_triggers
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan as plan_q
    from vibesynergy.query import plan_model

    family = plan_q.family(row.get("sport"))
    if family not in replan_triggers.PLAN_SPORTS:
        return None
    plan_id = plan_model.leading_plan(rt.engine)
    if plan_id is None:
        return None
    chosen = prefs.load(rt.settings.data_dir).get("plan_builder") or {}
    sports = replan_triggers.plan_sports(rt.engine, plan_id, row["date"], chosen)
    return family if sports and family not in sports else None


def _trigger_actions(found: dict[str, Any], info: dict[str, Any]) -> list[str]:
    """The actions of the fired KB triggers (#259)."""
    names = (found.get("triggers") or {}).get("fired") or []
    return [str((info.get(n) or {}).get("action") or "tune") for n in names]


def cause_of(
    rt, found: dict[str, Any], trigger_info: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The revision's cause from the changes: its kind (the first of race, event, injury,
    settings, disruption, trigger, comment), a text per change in the athlete's language
    ("Race added: Hometown 10K (B)") and the changes themselves. ``trigger_info``: the
    fired KB triggers' data (#259), by ``<id>:<key>``."""
    from vibesynergy import i18n
    from vibesynergy.coach_runner import replan_triggers
    from vibesynergy.core.user_datetime import format_user_date

    tr = i18n.for_settings(rt.settings)
    items: list[dict[str, Any]] = []
    races = found.get("races") or {}
    for how in ("added", "changed"):
        for ident in races.get(how) or []:
            row = _race_now(rt, ident)
            if row is None:
                continue
            is_race = row["kind"] == "race"
            what = "removed" if row["deleted_at"] is not None else how
            name = str(row["name"] or "")
            if is_race and row.get("priority"):
                name = f"{name} ({row['priority']})"
            texts = {
                (True, "added"): "Race added: {name}",
                (True, "changed"): "Race changed: {name}",
                (True, "removed"): "Race removed: {name}",
                (False, "added"): "Event added: {name}",
                (False, "changed"): "Event changed: {name}",
                (False, "removed"): "Event removed: {name}",
            }
            line = tr(texts[(is_race, what)], name=name)
            sport = _new_sport(rt, row) if what != "removed" else None
            if sport:
                # A sport the plan does not train yet (#254 builds its block; #259 triggers).
                line = tr("{line} (a sport the plan does not train yet)", line=line)
            items.append(
                {
                    "kind": "race" if is_race else "event",
                    "id": ident,
                    "what": what,
                    "priority": row.get("priority"),
                    "new_sport": sport,
                    "text": line,
                }
            )
    if found.get("injury"):
        items.append({"kind": "injury", "text": tr("Injury started")})
    if found.get("settings"):
        keys = sorted({k for v in found["settings"].values() for k in v})
        items.append({"kind": "settings", "settings": keys, "text": tr("Plan settings changed")})
    if found.get("missed_week"):
        monday = date.fromisoformat(found["missed_week"]["monday"])
        items.append(
            {
                "kind": "disruption",
                "monday": monday.isoformat(),
                "text": tr("Missed week: the week of {date}", date=format_user_date(monday)),
            }
        )
    info = trigger_info or {}
    for name in (found.get("triggers") or {}).get("fired") or []:
        item = info.get(name) or {"trigger": str(name).split(":", 1)[0]}
        items.append(
            {
                "kind": "trigger",
                "trigger": item.get("trigger"),
                "family": item.get("family"),
                "action": item.get("action"),
                "source": item.get("source"),
                "sports": item.get("sports"),
                "data": item.get("data") or {},
                "text": replan_triggers.text(tr, item),
            }
        )
    for said in (found.get("moment") or {}).get("happened") or []:
        day, _, name = str(said).partition(" ")
        items.append(
            {
                "kind": "moment",
                "date": day,
                "action": "tune",
                "text": tr(
                    "Optional moment happens: {name}, {date}",
                    name=name,
                    date=format_user_date(date.fromisoformat(day)),
                ),
            }
        )
    if found.get("comments"):
        items.append(
            {
                "kind": "comment",
                "comments": list(found["comments"].get("new") or []),
                "text": tr("Your comment on a plan revision"),
            }
        )
    order = ("race", "event", "injury", "settings", "disruption", "trigger", "moment", "comment")
    kinds = [k for k in order if any(i["kind"] == k for i in items)]
    text = "; ".join(i["text"] for i in items) or tr("Plan inputs changed")
    return {
        "kind": kinds[0] if kinds else "replan",
        "kinds": kinds,
        "text": text[:300],
        "items": items,
    }


def first_affected(
    rt,
    found: dict[str, Any],
    before: dict[str, Any],
    today: date,
    trigger_info: dict[str, Any] | None = None,
) -> date | None:
    """The first day the builder rebuilds from; None when its inputs did not change.

    - A settings change, or a race that anchors the season (an A race, or the last race,
      before or after the change): from next Monday, since every week of the season
      depends on it.
    - A B or C race, or an event: from the Monday of the week of its earliest date (old or
      new), minus the easy days before it that the KB season method gives that priority.

    - A KB trigger whose action is ``replan`` (#259): from next Monday, like a settings
      change (the builder starts from the recent training, #251).

    The rule itself is ``plan_changes.first_day``, shared with the preview (#245)."""
    from vibesynergy.query import plan_changes

    rebuild = "replan" in _trigger_actions(found, trigger_info or {})
    if not BUILDER_KINDS & set(found) and not rebuild:
        return None
    current = _race_info(_race_rows(rt, today))
    live = [
        date.fromisoformat(i["date"])
        for i in current.values()
        if i["kind"] == "race" and not i["deleted"]
    ]
    states: list[dict[str, Any]] = []
    races = found.get("races") or {}
    for ident in [*(races.get("added") or []), *(races.get("changed") or [])]:
        states += [s for s in (before.get(ident), current.get(ident)) if s]
    return plan_changes.first_day(
        rt.engine,
        today,
        settings=bool(found.get("settings")) or rebuild,
        states=states,
        last=max(live, default=None),
    )


# --- the run ---------------------------------------------------------------------------------


def _clear_pending(rt, payload: dict[str, Any]) -> None:
    """The run takes its changes: what still waits is only what came after."""
    from vibesynergy.coach_runner import settings as runner_settings

    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    pending = doc.get("pending")
    if isinstance(pending, dict) and pending.get("changes") == payload.get("changes"):
        doc.pop("pending", None)
        store.set(STATE_DOC, doc)


def prepare(rt, row: dict[str, Any], payload: dict[str, Any] | None, today: date) -> dict[str, Any]:
    """Before the model's first turn: the cause, the first affected week, and the builder's
    revision from that week (once: a retry finds it in the run's harness)."""
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import horizon, plan_builder, plan_model, plan_revision

    payload = payload or {}
    earlier = (row.get("harness") or {}).get("replan")
    if isinstance(earlier, dict) and earlier.get("cause"):
        return earlier
    _clear_pending(rt, payload)
    found = payload.get("changes") or {}
    info = payload.get("trigger_info") or {}
    cause = cause_of(rt, found, info)
    horizon_end = horizon.window(rt.settings.data_dir, today)[1]
    first = first_affected(rt, found, payload.get("race_before") or {}, today, info)
    actions = _trigger_actions(found, info)
    out: dict[str, Any] = {
        "cause": {k: cause[k] for k in ("kind", "kinds", "text", "items")},
        "from_day": first.isoformat() if first else None,
        "horizon_end": horizon_end.isoformat(),
        "revision": None,
        "builder": None,
    }
    if first is not None and plan_model.current_plan_id(rt.engine):
        try:
            done = plan_builder.apply(
                rt.engine,
                rt.settings.data_dir,
                today,
                reason=cause["text"],
                author=RUNNER_AUTHOR,
                cause=out["cause"],
                from_day=first,
                horizon_end=horizon_end,
            )
        except ValueError as exc:  # no race chosen, nothing to build: the AI coach still runs
            out["builder"] = {"error": str(exc)}
        else:
            out["revision"] = done["revision"] or _adopted(rt, payload)
            out["builder"] = {
                "counts": done["counts"],
                "kept": done["kept"][:40],
                "flags": done["flags"],
                "season": done["season"],
            }
    elif first is not None:
        out["builder"] = {"error": "there is no plan yet"}
    if out["revision"] is None:
        out["revision"] = _adopted(rt, payload)
    if actions:
        out["actions"] = sorted(set(actions))
    if "rerender" in actions and first is None and plan_model.current_plan_id(rt.engine):
        # New values, same structure (#259): the planned sessions built again from their
        # templates; hand edits and agreements stay. The builder's replan would do it too.
        out["rerender"] = _rerender(rt, today, cause, horizon_end, out["revision"])
        out["revision"] = out["revision"] or out["rerender"].get("revision")
    out["requests"] = [str(r) for r in payload.get("requests") or []][:5]
    out["method"] = _method(rt)
    comments = plan_revision.open_comments(rt.engine, exclude_author=RUNNER_AUTHOR)
    out["comments"] = [int(c["id"]) for c in comments]
    return out


def _rerender(
    rt, today: date, cause: dict[str, Any], horizon_end: date, revision: int | None
) -> dict[str, Any]:
    """Build the planned sessions after today again with the current values (#259,
    ``workout_rerender``), as one plan revision with the trigger as its cause (or into the
    run's revision). Sessions written or changed by hand, and agreements, stay."""
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import plan_builder, plan_model, plan_revision, workout_rerender
    from vibesynergy.store.schema import plan_session

    plan_id = plan_model.current_plan_id(rt.engine)
    try:
        found = workout_rerender.changes(rt.engine, today + timedelta(days=1), today)
    except ValueError as exc:
        return {"error": str(exc)}
    agreed = plan_builder.agreements(rt.engine, plan_id) if plan_id else set()
    ids = [c["session_id"] for c in found["changes"]]
    with rt.engine.connect() as conn:
        versions = dict(
            conn.execute(
                select(plan_session.c.id, plan_session.c.version).where(plan_session.c.id.in_(ids))
            ).all()
        )
    items = [
        {
            "id": c["session_id"],
            "date": date.fromisoformat(c["date"]),
            "name": c["name"],
            "sport": c["sport"],
            "description": c["description"],
            "template": c["template"],
            "layer": "season",
        }
        for c in found["changes"]
        if versions.get(c["session_id"]) not in agreed
    ]
    out: dict[str, Any] = {
        "changed": len(items),
        "unchanged": found["unchanged"],
        "not_from_a_template": found["not_from_a_template"],
        "agreements": len(found["changes"]) - len(items),
        "revision": None,
    }
    if not items:
        return out
    reason = cause["text"]
    try:
        if revision:
            done = plan_revision.amend(
                rt.engine,
                int(revision),
                reason=reason,
                author=RUNNER_AUTHOR,
                today=today,
                horizon_end=horizon_end,
                sessions=items,
            )
            out["revision"] = int(revision)
        else:
            done = plan_revision.apply(
                rt.engine,
                reason=reason,
                author=RUNNER_AUTHOR,
                cause={k: cause[k] for k in ("kind", "kinds", "text", "items")},
                today=today,
                horizon_end=horizon_end,
                sessions=items,
            )
            out["revision"] = done.get("revision")
    except (LookupError, ValueError) as exc:
        out["error"] = str(exc)
    return out


def _method(rt) -> dict[str, Any] | None:
    """The training method the plan follows, for the run's context (#253): its name, its
    adjust rules, intensity split and hard days. None without a KB definition."""
    from vibesynergy.portal import prefs
    from vibesynergy.query import plan_methods

    stored = prefs.load(rt.settings.data_dir).get("plan_builder") or {}
    return plan_methods.context(rt.engine, stored)


def _adopted(rt, payload: dict[str, Any]) -> int | None:
    """The revision a change carried out on purpose already applied (#245), when it still
    stands: the run tunes that one instead of making a second."""
    from vibesynergy.query import plan_revision

    for ident in sorted((r for r in payload.get("revisions") or [] if r), reverse=True):
        try:
            found = plan_revision.get(rt.engine, int(ident), full=False)
        except (LookupError, ValueError):
            continue
        if found.get("status") == plan_revision.APPLIED:
            return int(ident)
    return None


def after_run(rt) -> None:
    """When a replan run ends, however it ends: one mirror of the revision to intervals.icu
    (the builder's changes and the AI coach's tuning together, #229 phase 4). While the run
    writes, the mirror waits (``plan_model.revision_in_progress``)."""
    from vibesynergy.query import plan_model

    if getattr(rt, "jobs", None) is None:
        return
    try:
        plan_model.mirror_soon(rt.jobs)
    except Exception:  # the run's own outcome stands
        log.warning("queueing the mirror after the replan run failed", exc_info=True)


def finish(rt, run_id: int, prepared: dict[str, Any]) -> None:
    """After a good run: the comments it was shown are read."""
    from vibesynergy.query import plan_revision

    plan_revision.mark_read(rt.engine, prepared.get("comments") or [], run_id)


def start_lines(prepared: dict[str, Any]) -> str:
    """What the replan run is about, for its first message (Dutch, like the prompts)."""
    lines = [f"Aanleiding: {prepared['cause']['text']}."]
    for said in prepared.get("requests") or []:
        lines.append(f"De atleet vroeg erom: «{said}». Voer dat niet opnieuw uit; het staat al.")
    if prepared.get("revision"):
        lines.append(
            f"De planbouwer heeft het seizoen vanaf {prepared['from_day']} opnieuw opgebouwd: "
            f"herziening #{prepared['revision']}, al toegepast (blok revision). Stem haar af "
            "met vibesynergy_revision_tune; je wijzigingen komen in dezelfde herziening."
        )
    elif prepared.get("from_day"):
        error = (prepared.get("builder") or {}).get("error")
        lines.append(
            "De planbouwer veranderde niets"
            + (f" ({error})" if error else "")
            + ". Is er toch iets nodig, dan maakt je eerste vibesynergy_revision_tune een "
            "nieuwe herziening met deze aanleiding."
        )
    else:
        lines.append(
            "De planbouwer leest deze aanleiding niet; er is nog geen herziening. Is er iets "
            "nodig, dan maakt je eerste vibesynergy_revision_tune een nieuwe herziening met "
            "deze aanleiding."
        )
    triggers = [i for i in prepared["cause"].get("items") or [] if i.get("kind") == "trigger"]
    for item in triggers:
        lines.append(
            f"Signaal {item.get('trigger')} (regel [triggers] in {item.get('source')}, actie "
            f"{item.get('action')}): {item['text']}. Gegevens: "
            f"{json.dumps(item.get('data') or {}, ensure_ascii=False, default=str)[:400]}."
        )
    for item in prepared["cause"].get("items") or []:
        if item.get("kind") != "moment":
            continue
        lines.append(
            f"Een optioneel vast moment gaat toch door ({item['text']}): de planbouwer plant "
            "het nooit en houdt er niets voor vrij. Actie tune, alleen voor de week van "
            f"{item['date']}: controleer de spreiding van de harde dagen volgens de methode en "
            "verplaats of verlicht zo nodig een sessie in die week. Andere weken blijven staan."
        )
    rerender = prepared.get("rerender") or {}
    if rerender:
        lines.append(
            f"De geplande sessies zijn opnieuw opgebouwd met de nieuwe waarden: "
            f"{rerender.get('changed', 0)} veranderd, {rerender.get('unchanged', 0)} gelijk, "
            f"{rerender.get('not_from_a_template', 0)} met de hand geschreven (blijven staan)."
        )
    if triggers and set(prepared.get("actions") or []) <= {"tune"}:
        lines.append(
            "De actie is tune: stem alleen binnen de horizon af (rust erbij na te veel, een "
            "gemiste sleuteltraining verplaatsen of laten gaan, een stap terug bij lage "
            "readiness), volgens de regels van de methode."
        )
    if any(i.get("family") == "season_end" for i in triggers):
        lines.append(
            "Het seizoen (of het blok tot deze A-race) is voorbij: houd de herstelweken van de "
            "seizoensmethode aan en zet in de weeknotitie de vraag aan de atleet om zijn "
            "volgende seizoen in de planbouwer te plannen."
        )
    method = prepared.get("method")
    if method:
        lines.append(
            f"Het plan volgt de methode {method['name']} (artikel {method['article']}; blok "
            "revision, onderdeel method): houd bij het afstemmen haar intensiteitsverdeling, "
            "harde dagen en aanpasregels aan."
        )
    if prepared.get("comments"):
        lines.append(
            "Er zijn open opmerkingen van de atleet (blok revision_comments): beantwoord ze "
            "met answers in vibesynergy_revision_tune."
        )
    return "\n".join(lines)


def nothing_to_do(prepared: dict[str, Any]) -> bool:
    """The builder ran and changed nothing, and no comment waits: no model call is needed.
    An injury or a missed week always goes to the AI coach (the builder does not read
    them)."""
    kinds = set(prepared["cause"].get("kinds") or [])
    actions = set(prepared.get("actions") or [])
    if "trigger" in kinds and (not actions or "tune" in actions):
        return False  # a trigger whose action is tune is for the AI coach (#259)
    rerendered = "rerender" in prepared and not (prepared["rerender"] or {}).get("error")
    return (
        not prepared.get("revision")
        and not prepared.get("comments")
        and not (prepared.get("builder") or {}).get("error")
        and (bool(prepared.get("from_day")) or rerendered)
        and kinds <= {"race", "event", "settings", "trigger"}
    )
