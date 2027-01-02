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
- ``limits`` (#332): the athlete's limits in force today, one hash per limit of its text and
  reading (``limit_sports``: of the sports it pauses and its end). A new, changed or ended
  limit is a change, and so is one whose end date passed; a change of the sports rebuilds
  the season from next Monday, a change of exercises only rebuilds the sessions it touches
  (``limits.plan_sessions``).
- ``moment`` (#275): an optional fixed moment ("soms") happens after all. The builder never
  plans it and holds nothing for it; when the athlete adopts its RunSynergy group training,
  the portal adds that day here (``queue_moment``) and queues the run at once, action
  ``tune``: the AI coach adjusts that one week (hard-day spacing by the method).

- ``plan_review``: what the plan review found (``queue_review``, the findings' refs). The
  run corrects a text that is out of date itself (``plan_proposals.text_fixes``: the training
  stays the same) and makes one proposal of the rest.

- ``week_texts`` (#501): once, when the plan has notes for this week or the next three that are
  still plain prose, the run is asked to rewrite them in the shape of the knowledge-base
  article ``coach-writing-style`` (``add_week_texts``), as one revision with undo; the content
  stays, only the form changes. A flag in the state keeps it to one time.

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
2. When the builder's own inputs changed (its settings; a race no longer, #424),
   ``plan_builder.apply``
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
import threading
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from vibesynergy import ai_view
from vibesynergy.coach_runner import batching
from vibesynergy.core.timeutil import utc_now

log = logging.getLogger(__name__)

STATE_DOC = "replan_trigger"
ACTION = "replan.would_run"  # a change while the task is off (phase 1)
PENDING = "replan.pending"  # a change the task will follow
QUEUED = "replan.queued"  # the task was queued
TASK = "replan"
TRIGGER = "replan"
KINDS = (
    "races",
    "settings",
    "injury",
    "illness",
    "limits",
    "missed_week",
    "comments",
    "triggers",
    "moment",
    "week_texts",
    "week_notes",
)
WEEK_TEXTS_DONE = "week_texts_done"  # the one-time rewrite of the week texts was queued (#501)
WEEK_TEXT_WEEKS = 4  # this week and the next three
OFF = "replan.triggers_off"  # the KB triggers that are off changed (named, #259)
# The race fields a revision depends on (#229); notes, links and the like are not.
RACE_FIELDS = ("date", "end_date", "priority", "distance_m", "sport", "kind")
# A repeating event's fields (#424): in the hash only when one is set, so the hash of every
# other race and event stays as it was.
SERIES_FIELDS = ("repeat", "series_id", "occurrence", "duration_min", "session")
DEBOUNCE = timedelta(minutes=5)
MAX_WAIT = timedelta(minutes=30)
# The week note of today or tomorrow (#942): the daily advice reads it, so it does not wait
# for the evening, only until the athlete is done changing. Both stay under the advice's own
# wait (``triggers.DEFAULT_COLLAPSE_MINUTES``, 30): a queued replan holds the advice, so the
# new advice reads the new note.
NOTE_QUIET = timedelta(minutes=20)
NOTE_MAX_WAIT = timedelta(minutes=25)
# Once a day since the AI cost proposal (part B): the changes of a day wait for the evening
# moment (``batching``) and go in one run. The athlete's own comment on a revision does not
# wait: he asked for an answer.
DEFAULT_PER_DAY = 1
MAX_PER_DAY = 24
URGENT_KINDS = frozenset({"comments"})
# The athlete decides: what the app sees by itself (a logged complaint, weeks or trainings that
# were missed, poor recovery) never changes the plan. The AI coach weighs it and may make one
# proposal with its reason (``proposes``). What he chose himself (a race, a setting, a limit, a
# comment, a threshold he took over) is followed at once, as before.
WEIGHED_KINDS = frozenset({"injury", "illness", "missed_week", "plan_review"})
OWN_TRIGGERS = frozenset({"new_threshold"})
# Too small for a proposal of their own: one missed training or one extra one. The day's advice
# and the week's review see them.
SMALL_TRIGGERS = frozenset({"missed_key", "extra_load"})
# The builder's own inputs: only these make it run again. An injury, a missed week or a
# comment is for the AI coach (the builder does not read them). A race added, changed or
# removed is for the AI coach too since #424 part 2: it revises only the weeks around the
# race, and the generator never rebuilds an AI-built plan for it.
BUILDER_KINDS = frozenset({"settings"})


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
    from vibesynergy.store.schema import calendar_item

    with rt.engine.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(
                    calendar_item.c.id,
                    calendar_item.c.name,
                    calendar_item.c.deleted_at,
                    *[calendar_item.c[k] for k in (*RACE_FIELDS, *SERIES_FIELDS)],
                )
                .where(
                    (func.coalesce(calendar_item.c.end_date, calendar_item.c.date) >= today)
                    | calendar_item.c.repeat.isnot(None)
                    | (calendar_item.c.occurrence >= today)
                )
                # Only races rebuild the season (#424): an event that is no race changes
                # nothing in the plan; the AI coach adjusts it when asked.
                .where(calendar_item.c.kind == "race")
                .order_by(calendar_item.c.date, calendar_item.c.id)
            ).mappings()
        ]


def _races(rows: list[dict[str, Any]]) -> dict[str, str]:
    """One hash per race that is not over yet (a deleted one included)."""
    out = {}
    for row in rows:
        values = [*(row[k] for k in RACE_FIELDS), row["deleted_at"] is not None]
        series = [row.get(k) for k in SERIES_FIELDS]
        if any(v is not None for v in series):
            values.append(series)
        out[row["id"]] = _digest(values)
    return out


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


_WEIGHTS = "weights:"  # marks a hash of the weights alone
# Settings the sessions follow by themselves, without a new season or an AI round.
OWN_WAY = ("equipment", "agreements")


def _settings(rt) -> dict[str, str]:
    """One hash per stored plan builder setting. Of the equipment (#256) only the athlete's
    own weights, which decide the loads: the sessions follow the rest by themselves
    (``equipment_plan``)."""
    from vibesynergy.portal import prefs

    data_dir = getattr(getattr(rt, "settings", None), "data_dir", None)
    stored = prefs.load(data_dir).get("plan_builder") if data_dir is not None else None
    out = {key: _digest(value) for key, value in (stored or {}).items() if key not in OWN_WAY}
    if weights := ((stored or {}).get("equipment") or {}).get("weights"):
        out["equipment"] = _WEIGHTS + _digest(weights)
    return out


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


def _illnesses(rt) -> list[str]:
    """The illnesses that started (kind ``illness``), as ``id@onset``: urgent, like an injury."""
    from vibesynergy.store.schema import injury

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(injury.c.id, injury.c.onset)
            .where(injury.c.kind == "illness")
            .order_by(injury.c.onset, injury.c.id)
        ).all()
    return [f"{ident}@{onset.isoformat()}" for ident, onset in rows]


def _limits(rt, today: date) -> dict[str, dict[str, str]]:
    """The athlete's limits in force today (#332): a hash per limit, and per limit that
    pauses a sport a hash of its sports and end."""
    from vibesynergy.query import limits

    return limits.fingerprint(rt.engine, today)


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


@ai_view.only
def fingerprint(
    rt, today: date, *, previous: dict[str, Any] | None = None, now: datetime | None = None
) -> dict[str, Any]:
    rows = _race_rows(rt, today)
    return {
        "races": _races(rows),
        "race_info": _race_info(rows),
        "settings": _settings(rt),
        "injury": _injuries(rt),
        "illness": _illnesses(rt),
        "limits": _limits(rt, today),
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
    known, now = dict(before.get("settings") or {}), dict(after["settings"])
    # A fingerprint from before the row "What you can use" (#256) has all of the equipment in
    # one hash: that is no change.
    if not known.get("equipment", _WEIGHTS).startswith(_WEIGHTS):
        known.pop("equipment")
        now.pop("equipment", None)
    settings = _keyed(known, now)
    if settings:
        out["settings"] = settings
    started = sorted(set(after["injury"]) - set(before.get("injury") or []))
    if started:
        out["injury"] = {"started": started}
    # A fingerprint from before AI cost part B has no illnesses: those are no change.
    if "illness" in before:
        ill = sorted(set(after.get("illness") or []) - set(before.get("illness") or []))
        if ill:
            out["illness"] = {"started": ill}
    found_limits = limit_changes(before.get("limits"), after.get("limits"))
    if found_limits:
        out["limits"] = found_limits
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


def limit_changes(before: Any, after: Any) -> dict[str, list[str]]:
    """The limits added, changed or ended (or past their end date) between two fingerprints
    (#332), and ``sports``: those whose paused sports or end changed. A fingerprint from
    before limits existed has none: every limit then is new."""
    if after is None:
        return {}
    before = before if isinstance(before, dict) else {}
    found = _keyed(before.get("all") or {}, after.get("all") or {})
    out = {
        k: v
        for k, v in (
            ("added", found.get("added")),
            ("changed", found.get("changed")),
            ("ended", found.get("removed")),
        )
        if v
    }
    sports = _keyed(before.get("sports") or {}, after.get("sports") or {})
    moved = sorted({i for v in sports.values() for i in v})
    if moved:
        out["sports"] = moved
    return out


def _fired(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The KB triggers that fired (#259): a new key of a trigger that was there before."""
    from vibesynergy.coach_runner import replan_triggers

    if "signals" not in before:
        return {}  # the first check with the triggers: only the baseline
    found = replan_triggers.fired(before.get("signals"), after.get("signals") or {})
    return {k: v for k, v in found.items() if v.get("family") not in SMALL_TRIGGERS}


def split(
    found: dict[str, Any], info: dict[str, Any] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The changes the plan follows (the athlete's own choices), and those that are only
    weighed for a proposal. Each goes in a run of its own."""
    own = {k: v for k, v in found.items() if k not in WEIGHED_KINDS and k != "triggers"}
    weighed = {k: v for k, v in found.items() if k in WEIGHED_KINDS}
    names = (found.get("triggers") or {}).get("fired") or []
    mine = [
        n
        for n in names
        if ((info or {}).get(n) or {}).get("family", str(n).split(":", 1)[0]) in OWN_TRIGGERS
    ]
    for part, some in ((own, mine), (weighed, [n for n in names if n not in mine])):
        if some:
            part["triggers"] = {"fired": some}
    return own, weighed


def proposes(found: dict[str, Any], info: dict[str, Any] | None = None) -> bool:
    """A run for these changes only proposes; the plan stays as it is until the athlete's yes."""
    own, weighed = split(found, info)
    return bool(weighed) and not own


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
    fired_info = _fired(known, current) if known is not None else {}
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
            # What a change carried out on purpose added (``now``, its revisions, the
            # athlete's words, an interrupted run, #245 #267) stays with the new changes.
            doc["pending"] = {
                **waiting,
                "changes": _merge(waiting.get("changes") or {}, found),
                "race_before": before,
                "trigger_info": {**(waiting.get("trigger_info") or {}), **fired_info},
                "first": waiting.get("first") or now.isoformat(),
                "last": now.isoformat(),
            }
            log.info("replan pending: %s", found)
        else:
            log.info("replan would run (the replan task is off): %s", found)
        detail: dict[str, Any] = {"changes": found, "kinds": sorted(found)}
        if fired_info:
            detail["triggers"] = fired_info  # the trigger, its rule's article and its data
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
    """A replan is queued or running: never two at once (``_active_job``)."""
    return _active_job(rt) is not None


def _active_job(rt) -> dict[str, Any] | None:
    """The replan job that is queued, or running and not yet ended (#267): a job whose run
    has ended is still "running" in the queue while ``after_run`` finishes, and the next
    revision may be queued from there."""
    from vibesynergy.coach_runner import schedule
    from vibesynergy.store.schema import coach_run
    from vibesynergy.store.schema import job as job_table

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table.c.id, job_table.c.status, job_table.c.payload, job_table.c.created_at)
            .where(job_table.c.kind == schedule.JOB, job_table.c.status.in_(("queued", "running")))
            .order_by(job_table.c.id)
        ).mappings()
        for row in rows:
            payload = row["payload"]
            if not isinstance(payload, dict) or payload.get("job") != TASK:
                continue
            if row["status"] == "queued":
                return dict(row)
            status = conn.scalar(
                select(coach_run.c.status).where(
                    coach_run.c.job == TASK, coach_run.c.run_key == payload.get("run_key")
                )
            )
            if status in (None, "running"):
                return dict(row)
    return None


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


def _near_note(rt, pending: dict[str, Any], now: datetime) -> bool:
    """A week note waits for its rewrite and its week holds today or tomorrow (#942)."""
    from vibesynergy.coach_runner import runner

    today = now.astimezone(runner.zone(rt)).date()
    near = {
        (day - timedelta(days=day.weekday())).isoformat()
        for day in (today, today + timedelta(days=1))
    }
    return bool(near & set((pending["changes"].get("week_notes") or {}).get("weeks") or []))


def _urgent(rt, pending: dict[str, Any], now: datetime) -> bool:
    """These changes do not wait for the evening moment or the day's limit."""
    if URGENT_KINDS & set(pending["changes"]) or pending.get("now"):
        return True
    return _near_note(rt, pending, now) and (
        now - datetime.fromisoformat(pending["last"]) >= NOTE_QUIET
        or now - datetime.fromisoformat(pending["first"]) >= NOTE_MAX_WAIT
    )


def ready(rt, cfg, now: datetime) -> dict[str, Any] | None:
    """The pending changes a replan may take now, or None: they waited out the quiet time,
    the evening moment has come unless a comment, the week note of today or tomorrow or a
    change carried out on purpose is among them, no replan runs and the day's
    limit is not reached. The state is only read."""
    pending = state(rt).get("pending")
    if not isinstance(pending, dict) or not pending.get("changes"):
        return None
    # What the athlete chose goes first; what is only weighed gets a run of its own after it.
    own, weighed = split(pending["changes"], pending.get("trigger_info"))
    pending = {**pending, "changes": own or weighed}
    if not own:
        pending.pop("now", None)
    quiet = now - datetime.fromisoformat(pending["last"]) >= DEBOUNCE
    waited = now - datetime.fromisoformat(pending["first"]) >= MAX_WAIT
    # A change carried out on purpose (the athlete's Doorvoeren, or a change he asked the
    # AI coach for, #245) skips the quiet wait: the plan follows it at once.
    if not (quiet or waited or pending.get("now")):
        return None
    # The day's changes go in one run at the evening moment (AI cost part B). A comment, a
    # change the athlete carried out on purpose (#245), and the week note of
    # today or tomorrow once its own wait is over (#942), do not wait and are not held back
    # by the day's limit. They are in the day's count all the same.
    urgent = _urgent(rt, pending, now)
    if not urgent and batching.replan_waits(rt, cfg, now):
        return None
    limit = MAX_PER_DAY if urgent else per_day(rt)
    if busy(rt) or runs_today(rt, now) >= limit:
        return None  # waits for the running replan, or for tomorrow
    return pending


def due(rt, cfg, now: datetime | None = None) -> dict[str, Any] | None:
    """The replan to queue now, if any (the scheduler, every tick; ``check`` first). The
    state is only read here, so asking twice in one tick gives the same answer; the run
    clears the pending changes it takes (``prepare``)."""
    from vibesynergy.coach_runner import handler, runner

    now = now or utc_now()
    try:
        check(rt, now)
    except Exception:  # a failure here never stops the other runs
        log.exception("checking the replan fingerprint failed")
        return None
    try:
        release_stale(rt, now)  # held changes whose revision is gone (#267)
    except Exception:
        log.exception("carrying out the held plan changes failed")
    if not enabled(rt) or (cfg.tasks.get(TASK) or {}).get("on") is False:
        return None
    if not handler.builtin_runs(cfg, TASK):
        # The athlete's own AI agent replans (#643): nothing is queued here, so no revision
        # shows as running; the changes stay pending and ``inbox_item`` gives them as
        # ``coach.due`` until the agent's replan clears them (``trigger_inbox.log_mcp_replan``).
        return None
    try:
        add_week_texts(rt, now)
    except Exception:  # a failure here never stops the other runs
        log.exception("adding the week texts rewrite failed")
    pending = ready(rt, cfg, now)
    if pending is None:
        return None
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
            # The revision this one interrupted (#267): the AI coach tunes for both causes.
            "interrupted": pending.get("interrupted"),
        },
    }


def inbox_item(rt, cfg, now: datetime) -> dict[str, Any] | None:
    """The replan as a ``coach.due`` item (#643, ``trigger_inbox``): the same rules as
    ``due`` (the task is on, the quiet time, the evening moment, the day's limit), without
    queueing anything, so an AI agent over MCP replans when the built-in coach would. The
    changes and the cause are in its context; ``vibesynergy_plan_replan_preview`` and
    ``_apply`` run the builder, with the item's idempotency key as ``due_key``."""
    from vibesynergy.coach_runner import runner

    if not enabled(rt) or (cfg.tasks.get(TASK) or {}).get("on") is False:
        return None
    try:
        check(rt, now)
    except Exception:
        log.exception("checking the replan fingerprint failed")
        return None
    pending = ready(rt, cfg, now)
    if pending is None:
        return None
    key = run_key(pending)
    if runner.get_run(rt, TASK, key) is not None:
        return None
    cause = cause_of(rt, pending["changes"], pending.get("trigger_info") or {})
    return {
        "run_key": key,
        "for_date": now.astimezone(runner.zone(rt)).date().isoformat(),
        "due_at": pending["last"],
        "context": {
            "changes": pending["changes"],
            "cause": cause["text"],
            "urgent": _urgent(rt, pending, now),
            # The plan stays as it is until the athlete's yes: at most one proposal.
            "propose_only": proposes(pending["changes"], pending.get("trigger_info")),
        },
    }


def queue_now(
    rt,
    *,
    revision: int | None = None,
    request: str | None = None,
    interrupted: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Queue the replan for a change carried out on purpose, without the quiet wait (#245):
    the athlete's Doorvoeren in the portal, or a change he asked the AI coach for. The
    change itself is already saved and the builder's revision (``revision``) applied; the
    replan lets the AI coach fine-tune that same revision. ``request``: the athlete's words,
    for the run; ``interrupted``: the revision whose tuning this change interrupted (#267).
    Returns ``{"queued", "job_id"?, "why"?}``; ``why`` says why nothing was
    queued (the task is off, nothing changed, a replan is busy or the day's limit is hit:
    then it follows by the usual rules; a change carried out on purpose does not count
    toward the day's limit)."""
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
    if interrupted:
        pending["interrupted"] = interrupted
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


def add_week_texts(rt, now: datetime | None = None) -> list[str]:
    """The one-time rewrite of the plan's week texts (#501): once, the replan run rewrites
    the notes of this week and the next three that are still plain prose in the shape of the
    knowledge-base article ``coach-writing-style``, as one logged plan revision with undo.
    The change ``week_texts`` joins the pending changes (the run follows by the usual quiet
    wait); the flag is set the first time there is a plan to look at, so it never repeats.
    Returns the Mondays it asked for."""
    from vibesynergy.coach_runner import runner
    from vibesynergy.coach_runner import settings as runner_settings
    from vibesynergy.core.text import is_card_text
    from vibesynergy.query import plan_model

    now = now or utc_now()
    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    if doc.get(WEEK_TEXTS_DONE):
        return []
    plan_id = plan_model.current_plan_id(rt.engine)
    if plan_id is None:
        return []
    today = now.astimezone(runner.zone(rt)).date()
    monday = today - timedelta(days=today.weekday())
    notes, _ = plan_model.week_rows(
        rt.engine, plan_id, monday, monday + timedelta(weeks=WEEK_TEXT_WEEKS - 1)
    )
    weeks = [
        str(n["date"])
        for n in notes
        if str(n.get("description") or "").strip() and not is_card_text(n["description"])
    ]
    doc[WEEK_TEXTS_DONE] = now.isoformat()
    if weeks:
        found = {"week_texts": {"weeks": weeks}}
        waiting = dict(doc.get("pending") or {})
        doc["pending"] = {
            **waiting,
            "changes": _merge(waiting.get("changes") or {}, found),
            "first": waiting.get("first") or now.isoformat(),
            "last": now.isoformat(),
        }
        doc["last"] = {"at": now.isoformat(), "changes": found}
        _audit(rt, now, PENDING, {"changes": found, "kinds": ["week_texts"]})
    store.set(STATE_DOC, doc)
    return weeks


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


def queue_review(rt, refs: list[str], now: datetime | None = None) -> None:
    """What the plan review found joins the pending changes; the run follows by the usual rules
    (the evening moment, the day's limit)."""
    from vibesynergy.coach_runner import settings as runner_settings

    if not refs:
        return
    now = now or utc_now()
    found = {"plan_review": {"findings": sorted(refs)}}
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
    _audit(rt, now, PENDING, {"changes": found, "kinds": ["plan_review"]})


def queue_stale_notes(
    rt,
    *,
    revision: int | None,
    weeks: list[str],
    at_once: bool = True,
    large: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """A plan change left week notes that describe another week (``week_note_stale``, #733):
    the change ``week_notes`` (the Mondays) joins the pending changes and the AI coach
    rewrites those notes. After a rebuild (#755) the run is queued at once (``queue_now``).
    Without ``at_once`` (a small change, #942) several changes give one run: the note of today
    or tomorrow follows after ``NOTE_QUIET``, a later week's by the usual rules for plan
    changes (the evening moment and the day's limit). ``large``: the change also needs the AI
    coach's look at the weeks themselves (a rebuild always does), so the run is a full one
    (``notes_only``). With the task off it is only
    logged, like every change. Nothing is queued without weeks."""
    from vibesynergy.coach_runner import settings as runner_settings

    if not weeks:
        return {"queued": False, "why": "no_change"}
    now = now or utc_now()
    found = {"week_notes": {"weeks": sorted(set(weeks))}}
    if at_once or large:
        found["week_notes"]["rebuilt"] = sorted(set(weeks))
    if not enabled(rt):
        _audit(rt, now, ACTION, {"changes": found, "kinds": ["week_notes"]})
        return {"queued": False, "why": "off"}
    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    waiting = dict(doc.get("pending") or {})
    if revision and not at_once:  # the run tunes this revision when it comes
        waiting["revisions"] = sorted({*(waiting.get("revisions") or []), int(revision)})
    doc["pending"] = {
        **waiting,
        "changes": _merge(waiting.get("changes") or {}, found),
        "first": waiting.get("first") or now.isoformat(),
        "last": now.isoformat(),
    }
    doc["last"] = {"at": now.isoformat(), "changes": found}
    store.set(STATE_DOC, doc)
    _audit(rt, now, PENDING, {"changes": found, "kinds": ["week_notes"]})
    if not at_once:
        return {"queued": False, "why": "waits"}
    return queue_now(rt, revision=revision, now=now)


# A change to one session or week leaves at most two notes behind (a session moved to another
# week). More than that is a large change: the AI coach checks those weeks too (#1002).
SMALL_CHANGE_WEEKS = 2


class NoteWatch:
    """Weeks whose note a plan change left behind (#788); ``queued`` says what was done."""

    def __init__(self, rt, before: dict[str, tuple[Any, ...]]) -> None:
        self.rt = rt
        self.before = before
        self.weeks: list[str] = []
        self.queued: dict[str, Any] | None = None

    def finish(self, revision: int | None = None, *, large: bool = False) -> list[str]:
        """Compare the plan with how it was and note every week whose note no longer fits,
        for the AI coach's next replan run (#942). ``large``: a change of whole weeks (a
        concept), however few notes it left. Never fails the change itself."""
        from vibesynergy.query import plan_revision

        try:
            after = plan_revision.note_state(self.rt.engine)
            self.weeks = plan_revision.stale_between(self.before, after)
            if self.weeks:
                self.queued = queue_stale_notes(
                    self.rt,
                    revision=revision,
                    weeks=self.weeks,
                    at_once=False,
                    large=large or len(self.weeks) > SMALL_CHANGE_WEEKS,
                )
        except Exception:
            log.warning("queueing the week-note rewrite failed", exc_info=True)
        return self.weeks

    def merge_into(self, out: dict[str, Any]) -> dict[str, Any]:
        """Add what was found to a tool's result (``stale_notes``, ``queued``)."""
        if self.weeks:
            known = {str(w) for w in out.get("stale_notes") or []}
            out["stale_notes"] = sorted(known | set(self.weeks))
            if self.queued is not None and "queued" not in out:
                out["queued"] = self.queued
        return out


def watch_notes(rt) -> NoteWatch | None:
    """Start watching the week notes before a plan change: any change that alters a week's
    hours or sessions and not its note (a hand edit, a fine-tuning step, a revert, a concept)
    makes the AI coach rewrite that note (#788). None without a runtime."""
    from vibesynergy.query import plan_revision

    if rt is None or getattr(rt, "engine", None) is None:
        return None
    try:
        return NoteWatch(rt, plan_revision.note_state(rt.engine))
    except Exception:
        log.warning("reading the week notes failed", exc_info=True)
        return None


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
    from vibesynergy.store.schema import calendar_item

    with rt.engine.connect() as conn:
        row = (
            conn.execute(select(calendar_item).where(calendar_item.c.id == ident))
            .mappings()
            .first()
        )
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
    rt,
    found: dict[str, Any],
    trigger_info: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """The revision's cause from the changes: its kind (the first of race, event, injury,
    settings, disruption, trigger, comment), a text per change in the athlete's language
    ("Race added: Hometown 10K (B)") and the changes themselves. ``trigger_info``: the
    fired KB triggers' data (#259), by ``<id>:<key>``."""
    from vibesynergy import i18n
    from vibesynergy.coach_runner import replan_triggers
    from vibesynergy.core.user_datetime import format_user_date, format_user_short_day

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
    if found.get("illness"):
        items.append({"kind": "illness", "text": tr("Illness started")})
    if found.get("limits"):
        from vibesynergy.query import limits as athlete_limits

        items += athlete_limits.cause_items(rt.engine, found["limits"], tr)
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
                    date=format_user_short_day(date.fromisoformat(day), tr.lang),
                ),
            }
        )
    if found.get("week_texts"):
        items.append(
            {
                "kind": "week_text",
                "weeks": list(found["week_texts"].get("weeks") or []),
                "action": "tune",
                "text": tr("Week texts in the new shape"),
            }
        )
    if found.get("week_notes"):
        items.append(
            {
                "kind": "week_note",
                "weeks": list(found["week_notes"].get("weeks") or []),
                "rebuilt": bool(found["week_notes"].get("rebuilt")),
                "action": "tune",
                "text": tr("Week notes after a rebuild"),
            }
        )
    if found.get("plan_review"):
        from vibesynergy.core.timeutil import user_today
        from vibesynergy.query import plan_panel, plan_review

        refs = set(found["plan_review"].get("findings") or [])
        day = today or user_today()
        # Only what still holds: a finding goes when its session or week changed meanwhile.
        still = [
            {
                **{k: f[k] for k in ("ref", "session_id", "monday", "name", "found", "fix")},
                "date": f["date"].isoformat(),
            }
            for task in (plan_review.TASK, plan_panel.TASK)
            for f in plan_review.open_findings(rt.engine, day, task)
            if f["ref"] in refs and not f.get("ignored")
        ]
        if still:
            items.append({"kind": "plan_review", "findings": still, "text": tr("Plan review")})
    if found.get("comments"):
        items.append(
            {
                "kind": "comment",
                "comments": list(found["comments"].get("new") or []),
                "text": tr("Your comment on a plan revision"),
            }
        )
    order = (
        "race",
        "event",
        "injury",
        "illness",
        "limit",
        "settings",
        "disruption",
        "trigger",
        "moment",
        "week_text",
        "week_note",
        "comment",
        "plan_review",
    )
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
    # A limit that pauses a sport, or stops pausing one, reshapes the season (#332).
    rebuild = rebuild or bool((found.get("limits") or {}).get("sports"))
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


def clear_pending(rt, payload: dict[str, Any]) -> None:
    """The run takes its changes: what still waits is only what came after."""
    from vibesynergy.coach_runner import settings as runner_settings

    store = runner_settings.store(rt)
    doc = dict(store.get(STATE_DOC) or {})
    pending = doc.get("pending")
    if not isinstance(pending, dict):
        return
    own, weighed = split(pending.get("changes") or {}, pending.get("trigger_info"))
    if payload.get("changes") == own:
        # What was carried out on purpose belongs to the changes this run takes.
        rest = {k: pending[k] for k in ("trigger_info", "first", "last") if k in pending}
        rest["changes"] = weighed
    elif payload.get("changes") == weighed:
        rest = {**pending, "changes": own}
    elif payload.get("changes") == pending.get("changes"):
        rest = {}
    else:
        return
    if rest.get("changes"):
        doc["pending"] = rest
    else:
        doc.pop("pending", None)
    store.set(STATE_DOC, doc)


@ai_view.only
def prepare(rt, row: dict[str, Any], payload: dict[str, Any] | None, today: date) -> dict[str, Any]:
    """Before the model's first turn: the cause, the first affected week, and the builder's
    revision from that week (once: a retry finds it in the run's harness)."""
    from vibesynergy.coach_runner.runner import RUNNER_AUTHOR
    from vibesynergy.query import horizon, plan_builder, plan_model, plan_revision, ready_plans

    payload = payload or {}
    earlier = (row.get("harness") or {}).get("replan")
    if isinstance(earlier, dict) and earlier.get("cause"):
        return earlier
    clear_pending(rt, payload)
    found = payload.get("changes") or {}
    info = payload.get("trigger_info") or {}
    cause = cause_of(rt, found, info, today)
    horizon_end = horizon.window(rt.settings.data_dir, today)[1]
    propose = proposes(found, info)
    first = None
    actions: list[str] = []
    if not propose:
        first = first_affected(rt, found, payload.get("race_before") or {}, today, info)
        actions = _trigger_actions(found, info)
    out: dict[str, Any] = {
        "cause": {k: cause[k] for k in ("kind", "kinds", "text", "items")},
        "from_day": first.isoformat() if first else None,
        "horizon_end": horizon_end.isoformat(),
        "revision": None,
        "builder": None,
        "propose": propose,
        # What the plan review found may be a text that is out of date: that it corrects itself.
        "texts": "plan_review" in cause["kinds"],
    }
    if first is not None and ready_plans.active(rt.engine, today):
        # A ready-made plan is authored content: the builder does not rebuild over it (#430).
        out["builder"] = {"error": "a ready-made plan is in the calendar"}
    elif first is not None and plan_model.current_plan_id(rt.engine):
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
    if out["revision"] is None and not propose:
        out["revision"] = _adopted(rt, payload)
    if actions:
        out["actions"] = sorted(set(actions))
    if found.get("limits") and plan_model.current_plan_id(rt.engine):
        # The sessions a limit changes (#332): this week's too, and the exercises in every
        # strength, mobility and core session; into the run's revision when it has one.
        from vibesynergy.query import plan_changes

        out["limits"] = plan_changes.limit_sessions(
            rt.engine,
            today,
            reason=cause["text"],
            author=RUNNER_AUTHOR,
            cause=out["cause"],
            horizon_end=horizon_end,
            revision=out["revision"],
            rebuilt_from=first if out["builder"] and "error" not in out["builder"] else None,
            language=_plan_language(rt.settings.data_dir),
            data_dir=rt.settings.data_dir,
        )
        # Its own when the run's was undone meanwhile.
        out["revision"] = out["limits"].get("revision") or out["revision"]
    if "rerender" in actions and first is None and plan_model.current_plan_id(rt.engine):
        # New values, same structure (#259): the planned sessions built again from their
        # templates; hand edits and agreements stay. The builder's replan would do it too.
        out["rerender"] = _rerender(rt, today, cause, horizon_end, out["revision"])
        out["revision"] = out["revision"] or out["rerender"].get("revision")
    out["requests"] = [str(r) for r in payload.get("requests") or []][:5]
    if isinstance(payload.get("interrupted"), dict):
        out["interrupted"] = payload["interrupted"]
    out["method"] = _method(rt)
    # A comment is answered by the run it starts itself, not by one that only proposes.
    comments = (
        [] if propose else plan_revision.open_comments(rt.engine, exclude_author=RUNNER_AUTHOR)
    )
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
    read_at = plan_model.version_now(rt.engine, plan_id)
    try:
        found = workout_rerender.changes(
            rt.engine, today + timedelta(days=1), today, data_dir=rt.settings.data_dir
        )
    except ValueError as exc:
        return {"error": str(exc)}
    ids = [c["session_id"] for c in found["changes"]]
    with rt.engine.connect() as conn:
        versions = dict(
            conn.execute(
                select(plan_session.c.id, plan_session.c.version).where(plan_session.c.id.in_(ids))
            ).all()
        )
    agreed: set[str] = set()
    if plan_id:
        is_agreed = plan_builder.agreed_on(rt.engine, plan_id, asked=False)
        agreed = {ident for ident, n in versions.items() if is_agreed(n, "session", ident)}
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
        if c["session_id"] not in agreed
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
                language=_plan_language(rt.settings.data_dir),
                read_at=read_at,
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
                language=_plan_language(rt.settings.data_dir),
                read_at=read_at,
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
    writes, the mirror waits (``plan_model.revision_in_progress``). Then the changes that
    waited behind it are carried out (``release``, #267)."""
    from vibesynergy.query import plan_model

    if getattr(rt, "jobs", None) is None:
        return
    try:
        release(rt)
    except Exception:  # the run's own outcome stands; the scheduler tries again
        log.exception("carrying out the changes that waited for the replan run failed")
    try:
        plan_model.mirror_soon(rt.jobs)
    except Exception:  # the run's own outcome stands
        log.warning("queueing the mirror after the replan run failed", exc_info=True)


def finish(rt, run_id: int, prepared: dict[str, Any]) -> None:
    """After a good run: the comments it was shown are read."""
    from vibesynergy.query import plan_revision

    plan_revision.mark_read(rt.engine, prepared.get("comments") or [], run_id)


def notes_only(prepared: dict[str, Any] | None) -> bool:
    """The run only rewrites week notes that small plan changes left behind (#1002): it needs
    the planned sessions and the writing style, not the whole method, so it is shown few tools
    (``task_tools``, family ``replan_notes``). After a rebuild, a concept or a change of many
    weeks the AI coach checks those weeks as well, so that stays a full run; so does a run
    with anything else to do."""
    prepared = prepared or {}
    items = (prepared.get("cause") or {}).get("items") or []
    return (
        bool(items)
        and all(i.get("kind") == "week_note" and i.get("rebuilt") is False for i in items)
        and not any(
            prepared.get(k)
            for k in ("builder", "limits", "rerender", "requests", "interrupted", "comments")
        )
    )


def start_lines(prepared: dict[str, Any]) -> str:
    """What the replan run is about, for its first message (Dutch, like the prompts)."""
    lines = [f"Aanleiding: {prepared['cause']['text']}."]
    for said in prepared.get("requests") or []:
        lines.append(f"De atleet vroeg erom: «{said}». Voer dat niet opnieuw uit; het staat al.")
    reviewed = [
        f
        for item in prepared["cause"].get("items") or []
        if item.get("kind") == "plan_review"
        for f in item.get("findings") or []
    ]
    if reviewed:
        said = "; ".join(
            f"{f.get('name') or 'week'} {f['date']}"
            + (f" (session_id {f['session_id']})" if f.get("session_id") else "")
            + f": {f['found']} {f['fix']}"
            for f in reviewed
        )
        lines.append(
            f"Dit vond de onafhankelijke plancontrole: {said} Beoordeel elk punt zelf aan het plan "
            "en de kennisbank; klopt het niet of doet het er niet toe, laat het dan rusten. "
            "Schrijf er de atleet niets over. Is alleen een tekst verouderd of onjuist (de "
            "uitleg boven een training of een weeknotitie), herstel die dan eerst, met één "
            "aanroep van vibesynergy_revision_tune waarin alleen teksten staan: laat naam, dag, "
            "sport, stappen, oefeningen en gewichten letterlijk zoals ze zijn. Dat geldt meteen. "
            "Moet de training zelf anders, doe daarna één voorstel in één andere aanroep; dat "
            "verandert pas iets als de atleet ja zegt. Beschrijf in reason wat er anders wordt "
            "en waarom, in gewone woorden, zonder de plancontrole te noemen."
        )
    if prepared.get("propose") and set(prepared["cause"].get("kinds") or []) != {"plan_review"}:
        lines.append(
            f"Deze run verandert {'verder ' if reviewed else ''}niets aan het plan: de atleet "
            "beslist zelf. Weeg of de komende "
            "weken aanpassing nodig hebben. Een kleine klacht, een losse gemiste training of een "
            "mindere nacht is geen reden: laat het schema dan staan en doe niets. Kijk ook of er "
            "al een bekende reden is (een open klacht, een notitie, vakantie); noem die gewoon "
            "als reden en vraag er niet naar. Is een aanpassing echt zinvol, doe dan één "
            "voorstel met één aanroep van vibesynergy_revision_tune: alleen de sessies en weken "
            "die ertoe doen, binnen het doel, de methode en de kennisbank. Zet in reason rustig "
            "en zonder alarm waarom, waar het op steunt en wat er gebeurt als hij het schema laat "
            "staan. Stel geen diagnose. Het voorstel staat daarna bij de atleet onder Wacht op "
            "jou en verandert pas iets als hij ja zegt."
        )
    elif prepared.get("propose"):
        pass
    elif prepared.get("revision"):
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
    stopped = prepared.get("interrupted") or {}
    if stopped:
        which = f"herziening #{stopped['revision']}" if stopped.get("revision") else "de vorige run"
        lines.append(
            f"Deze wijziging onderbrak {which} (aanleiding: {stopped.get('cause') or '?'}) "
            "voordat die was afgestemd; wat de planbouwer daar deed staat. Stem nu af vanuit "
            "de samengevoegde stand en neem beide aanleidingen mee."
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
    for item in prepared["cause"].get("items") or []:
        if item.get("kind") != "week_text":
            continue
        lines.append(
            "Eenmalig (writing-style): de weeknotities van de weken met maandag "
            f"{', '.join(item.get('weeks') or [])} zijn nog gewone alinea's. Schrijf elke van "
            "die notities opnieuw in de opzet van het kennisbankartikel coach-writing-style "
            "(titel, kern, Totalen, Per dag, Let op, Daarna), met vibesynergy_revision_tune "
            "(weeks: monday en note). Verander niets aan de inhoud: dezelfde uren, dagen, "
            "sessies en waarschuwingen, alleen de vorm. Gebruik alleen wat in de oude notitie "
            "en het plan staat. Noem het in je reason in één zin. Wijzig verder niets; het "
            "komt als één herziening in het log en is te herstellen."
        )
    stale = sorted(
        {
            str(w)
            for flag in (prepared.get("builder") or {}).get("flags") or []
            if flag.get("kind") == "week_note_stale"
            for w in flag.get("weeks") or []
        }
        | {
            str(w)
            for item in prepared["cause"].get("items") or []
            if item.get("kind") == "week_note"
            for w in item.get("weeks") or []
        }
    )
    if stale:
        lines.append(
            "De uren of sessies van de weken met maandag "
            f"{', '.join(stale)} zijn veranderd, maar hun weeknotitie niet (flag "
            "week_note_stale): die notitie beschrijft een andere week. Schrijf elke van die "
            "notities opnieuw met vibesynergy_revision_tune (weeks: monday en note), in de "
            "opzet van coach-writing-style, met de uren en de race-prioriteit zoals de week "
            "ze nu heeft. Gebruik alleen wat in het plan staat: in een wedstrijdweek alleen "
            "geplande sessies met hun geplande duur, geen extra sessie en geen andere limiet; "
            "een herstelweek beschrijft herstel. De plancontrole "
            "week.note_matches laat zien welke notities nog niet kloppen."
        )
        # Said beforehand (#1002): learned only from the check, it had the same notes
        # written two to four times.
        lines.append(
            "Zo telt een notitie goed op: Totalen beschrijft de geplande sessies, en alleen "
            "wat meetelt voor de uren van de week. Dat staat per week in hours_detail van "
            "vibesynergy_plan_model: covers (endurance: alleen zwemmen, fietsen en lopen; all: "
            "ook kracht), counted_min (wat meetelt) en target_min (de uren van de week). Core "
            "en mobiliteit tellen nooit mee en een vast moment ook niet altijd "
            "(non_counting_min); wat niet meetelt staat alleen bij zijn dag. De plancontrole "
            "legt de som van Totalen naast de uren van de week. Uren die de atleet zelf koos "
            "blijven staan, en in een wedstrijdweek zit de wedstrijd zelf in de uren: noem "
            "zo'n verschil met de sessies hooguit in één regel onder Let op. Heeft een week "
            "geen uren, dan volgen de totalen gewoon uit de sessies. Lees eerst alle weken die "
            "je herschrijft, schrijf hun notities dan in één aanroep, en "
            "verbeter daarna alleen een notitie die in findings staat."
        )
    if notes_only(prepared):
        lines.append(
            "Deze run herschrijft alleen die notities, na een kleine wijziging. Lees daarvoor "
            "alleen coach-writing-style en de weken zelf (vibesynergy_plan_model); stap 2, 3, "
            "3a en 3b van de werkwijze gelden niet en de sessies blijven zoals ze zijn."
        )
    rerender = prepared.get("rerender") or {}
    if rerender:
        lines.append(
            f"De geplande sessies zijn opnieuw opgebouwd met de nieuwe waarden: "
            f"{rerender.get('changed', 0)} veranderd, {rerender.get('unchanged', 0)} gelijk, "
            f"{rerender.get('not_from_a_template', 0)} met de hand geschreven (blijven staan)."
        )
    if triggers and not prepared.get("propose") and set(prepared.get("actions") or []) <= {"tune"}:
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
    if prepared.get("propose") and not kinds:
        return True  # the plan review's findings no longer hold
    actions = set(prepared.get("actions") or [])
    if "trigger" in kinds and (not actions or "tune" in actions):
        return False  # a trigger whose action is tune is for the AI coach (#259)
    if prepared.get("interrupted"):
        return False  # the interrupted revision was not tuned yet (#267)
    rerendered = "rerender" in prepared and not (prepared["rerender"] or {}).get("error")
    return (
        not prepared.get("revision")
        and not prepared.get("comments")
        and not (prepared.get("builder") or {}).get("error")
        and (bool(prepared.get("from_day")) or rerendered)
        and kinds <= {"race", "event", "settings", "trigger"}
    )


# --- progress, a change while one runs, and interrupting (#267) --------------------------------
#
# A revision runs in three steps: the builder (queued, or ``prepare``), the AI coach's
# fine-tuning (the model's turns) and the mirror to intervals.icu and from there Garmin (the
# ``plan_mirror`` job after the run). ``progress`` reads them from the job queue and the run,
# for the portal's status line and the AI coach (MCP). A change while one runs is **held**
# (``hold``): the athlete's Doorvoeren with "Wacht en voer daarna uit", and every direct
# change of an AI coach (MCP). When the run ends, ``release`` carries the held changes out
# (``after_run``), so the plan follows them from the state the running revision left.
# "Onderbreken en nu uitvoeren" also asks the run to stop (``interrupt``): the runner checks
# ``cancelled`` before each model turn and tool call, so the builder's revision stands, the
# fine-tuning stops between two steps (never halfway a write) and the revision's entry says
# it was interrupted (``interrupted``). Every revision keeps its own one undo.

CANCEL_DOC = "replan_cancel"
HELD_DOC = "replan_held"
STEPS = ("builder", "coach", "mirror")
INTERRUPTED = "interrupted"  # the stop reason of a run that a newer change interrupted
HELD = "replan.held"  # a change that waits for the running revision (audit)
INTERRUPT = "replan.interrupt"  # the athlete interrupted the running revision (audit)
RELEASED = "replan.released"  # the held changes were carried out (audit)
DONE_SHOWN = timedelta(minutes=10)  # "Schema herzien" stays this long after the run
MIRROR_SHOWN = timedelta(minutes=30)  # a mirror after this is not the revision's own
HELD_STALE = timedelta(minutes=2)  # held changes with no run to wait for (a restart)
MAX_HELD = 50
_LOCK = threading.Lock()


def _store(rt):
    from vibesynergy.coach_runner import settings as runner_settings

    return runner_settings.store(rt)


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _held_doc(rt) -> dict[str, Any]:
    doc = _store(rt).get(HELD_DOC)
    return dict(doc) if isinstance(doc, dict) else {}


def held(rt) -> list[dict[str, Any]]:
    """The changes that wait for the running revision, oldest first."""
    return [i for i in _held_doc(rt).get("items") or [] if isinstance(i, dict)]


def _run_row(rt, run_key: Any) -> dict[str, Any] | None:
    from vibesynergy.store.schema import coach_run

    with rt.engine.connect() as conn:
        row = (
            conn.execute(
                select(coach_run).where(coach_run.c.job == TASK, coach_run.c.run_key == run_key)
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def _mirror_waits(rt) -> bool:
    from vibesynergy.query import plan_model
    from vibesynergy.store.schema import job as job_table

    with rt.engine.connect() as conn:
        return (
            conn.execute(
                select(job_table.c.id).where(
                    job_table.c.kind == plan_model.MIRROR_JOB,
                    job_table.c.status.in_(("queued", "running")),
                )
            ).first()
            is not None
        )


def _step(n: int) -> dict[str, Any]:
    return {"step": n, "steps": len(STEPS), "phase": STEPS[n - 1]}


def progress(rt, now: datetime | None = None) -> dict[str, Any]:
    """Where the revision is: ``state`` idle, running (``step`` 1 to 3 with its ``phase``:
    builder, coach, mirror) or done (``outcome`` done, interrupted or failed, for
    ``DONE_SHOWN``); ``started_at``, ``revision`` (its link), ``stopping`` (asked to stop)
    and ``held`` (changes that wait for it)."""
    now = now or utc_now()
    out: dict[str, Any] = {"state": "idle", "held": len(held(rt))}
    active = _active_job(rt)
    if active is not None:
        key = (active.get("payload") or {}).get("run_key")
        run = _run_row(rt, key)
        prepared = ((run or {}).get("harness") or {}).get("replan")
        tuning = bool(run and run["status"] == "running" and isinstance(prepared, dict))
        adopted = [int(r) for r in (active["payload"].get("payload") or {}).get("revisions") or []]
        revision = (prepared or {}).get("revision") if tuning else None
        cancel = _store(rt).get(CANCEL_DOC)
        out.update(
            state="running",
            **_step(2 if tuning else 1),
            started_at=_iso(active["created_at"]),
            revision=revision or (max(adopted) if adopted else None),
            stopping=isinstance(cancel, dict) and cancel.get("run_key") == key,
            run_key=key,
        )
        return out
    from vibesynergy.store.schema import coach_run

    with rt.engine.connect() as conn:
        last = (
            conn.execute(
                select(coach_run)
                .where(coach_run.c.job == TASK, coach_run.c.finished_at.is_not(None))
                .order_by(coach_run.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
    if last is None:
        return out
    prepared = (last.get("harness") or {}).get("replan") or {}
    since = now - last["finished_at"]
    revision = prepared.get("revision")
    common = {
        "started_at": _iso(last["started_at"]),
        "finished_at": _iso(last["finished_at"]),
        "revision": revision,
        "run_key": last["run_key"],
    }
    if revision and since <= MIRROR_SHOWN and _mirror_waits(rt):
        return {**out, **common, "state": "running", **_step(3), "stopping": False}
    if since <= DONE_SHOWN:
        outcome = "failed" if last["status"] == "failed" else "done"
        if last.get("stop_reason") == INTERRUPTED:
            outcome = INTERRUPTED
        return {**out, **common, "state": "done", "outcome": outcome}
    return out


def running(rt, now: datetime | None = None) -> dict[str, Any] | None:
    """The revision that runs now (the builder or the AI coach), else None. The mirror after
    it is no reason to wait: a new change then goes through at once."""
    found = progress(rt, now)
    return found if found["state"] == "running" and found["step"] < 3 else None


def summary(found: dict[str, Any]) -> str:
    """The progress in one English sentence, for the AI coach (MCP)."""
    if found.get("state") == "running":
        what = {
            "builder": "the plan builder rebuilds the season",
            "coach": "the AI coach fine-tunes it",
            "mirror": "its workouts go out to the connected services",
        }[found["phase"]]
        text = (
            f"A plan revision is running (step {found['step']} of {found['steps']}: {what}), "
            f"started {found.get('started_at')}."
        )
        if found.get("stopping"):
            text += " It was asked to stop for a newer change."
    elif found.get("state") == "done":
        text = f"The last plan revision ended ({found.get('outcome')})."
        if found.get("revision"):
            text += f" Revision #{found['revision']}."
    else:
        text = "No plan revision is running."
    if found.get("held"):
        text += f" {found['held']} change(s) wait and are carried out when it ends."
    return text


def hold(rt, item: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Keep a change until the running revision ends (``release``). ``item`` is one of:

    - ``{"kind": "commit", "edits", "author", "builder_author", "reason", "previewed"}``: the
      athlete's Doorvoeren, not saved yet;
    - ``{"kind": "follow", "races", "settings", "limits"?, "author", "request"}``: an AI
      coach's saved race or setting change, or a limit change (#332), that the builder
      still follows;
    - ``{"kind": "tool", "name", "arguments", "author", "reason"}``: an AI coach's direct
      plan change, carried out as ``plan_proposals.execute``.

    Returns the progress."""
    now = now or utc_now()
    with _LOCK:
        doc = _held_doc(rt)
        items = [*held(rt), {**json.loads(json.dumps(item, default=str)), "at": now.isoformat()}]
        doc["items"] = items[-MAX_HELD:]
        _store(rt).set(HELD_DOC, doc)
    _audit(rt, now, HELD, {"kind": item.get("kind"), "tool": item.get("name")})
    return progress(rt, now)


def interrupt(rt, now: datetime | None = None) -> dict[str, Any] | None:
    """Ask the running revision to stop (#267): the builder's revision stands, the AI
    coach's fine-tuning stops at its next step. None when nothing runs."""
    now = now or utc_now()
    active = _active_job(rt)
    if active is None:
        return None
    key = (active.get("payload") or {}).get("run_key")
    _store(rt).set(CANCEL_DOC, {"run_key": key, "at": now.isoformat()})
    _audit(rt, now, INTERRUPT, {"run_key": key})
    return progress(rt, now)


def cancelled(rt, run_key: str) -> bool:
    """The run was asked to stop (``interrupt``); the runner asks before each step."""
    doc = _store(rt).get(CANCEL_DOC)
    return isinstance(doc, dict) and bool(run_key) and doc.get("run_key") == run_key


def _plan_language(data_dir: Any) -> str:
    """The language of the plan's texts: the athlete's choice, else Dutch (#273)."""
    from vibesynergy.query import plan_changes

    return plan_changes.plan_language(data_dir)


def interrupted(rt, run_id: int, run_key: str, prepared: dict[str, Any]) -> None:
    """The run stopped for a newer change: its revision's entry says so, and the next
    revision (``release``) is told what was left untuned."""
    from vibesynergy.query import plan_revision

    revision = prepared.get("revision")
    if revision:
        try:
            plan_revision.mark_interrupted(
                rt.engine, int(revision), _plan_language(rt.settings.data_dir)
            )
        except (LookupError, ValueError):
            log.warning("marking revision %s as interrupted failed", revision, exc_info=True)
    with _LOCK:
        doc = _held_doc(rt)
        doc["interrupted"] = {
            "run_id": run_id,
            "revision": revision,
            "cause": ((prepared.get("cause") or {}).get("text") or "")[:300],
        }
        _store(rt).set(HELD_DOC, doc)
        current = _store(rt).get(CANCEL_DOC)
        if isinstance(current, dict) and current.get("run_key") == run_key:
            _store(rt).set(CANCEL_DOC, {})


def release(rt, now: datetime | None = None) -> dict[str, Any]:
    """Carry out the held changes once no revision runs: the AI coach's direct changes in
    the order they came, the athlete's waiting Doorvoeren (``plan_changes.commit``: one
    revision, the next ones held again behind it), then the AI coach's saved race and
    setting changes in one ``plan_changes.follow`` (one builder revision from the combined
    state, and the replan queued at once to tune it; a change of the equipment on its own)."""
    from vibesynergy.coach_runner import runner
    from vibesynergy.query import equipment_plan, plan_changes, plan_proposals

    now = now or utc_now()
    if busy(rt):
        return {"released": 0, "why": "busy"}
    with _LOCK:
        doc = _held_doc(rt)
        items = [i for i in doc.get("items") or [] if isinstance(i, dict)]
        stopped = doc.get("interrupted") if isinstance(doc.get("interrupted"), dict) else None
        if items or stopped:
            _store(rt).set(HELD_DOC, {})
    out: dict[str, Any] = {"released": len(items), "tools": [], "commits": [], "follow": None}
    if not items:
        return out
    for item in (i for i in items if i.get("kind") == "tool"):
        try:
            plan_proposals.execute(
                rt.engine,
                str(item.get("name")),
                dict(item.get("arguments") or {}),
                author=str(item.get("author") or "mcp"),
                reason=str(item.get("reason") or ""),
                data_dir=rt.settings.data_dir,
                rt=rt,
            )
            out["tools"].append({"name": item.get("name"), "done": True})
        except (LookupError, ValueError) as exc:  # the plan moved on: named, not retried
            log.warning("a held plan change failed: %s: %s", item.get("name"), exc)
            out["tools"].append({"name": item.get("name"), "done": False, "error": str(exc)})
    for item in (i for i in items if i.get("kind") == "commit"):
        # The athlete's Doorvoeren that waited (#267): carried out now, or held again when
        # another revision got in first; one revision each.
        try:
            done = plan_changes.commit(
                rt,
                list(item.get("edits") or []),
                author=str(item.get("author") or "portal"),
                builder_author=str(item.get("builder_author") or "athlete"),
                today=now.astimezone(runner.zone(rt)).date(),
                reason=str(item.get("reason") or "changed in the portal"),
                when="after",
                interrupted=stopped,
                previewed=bool(item.get("previewed")),
            )
            out["commits"].append({"revision": done.get("revision"), "held": "behind" in done})
        except (LookupError, ValueError) as exc:  # the race is gone, the setting no longer fits
            log.warning("a held plan change could not be carried out: %s", exc)
            out["commits"].append({"error": str(exc)})
        stopped = None  # only the first is told about the interrupted revision
    follows = [i for i in items if i.get("kind") == "follow"]
    if follows:
        races: dict[str, Any] = {}
        for item in follows:
            for ident, before in item.get("races") or []:
                races.setdefault(str(ident), before)
        keys = sorted({str(k) for item in follows for k in item.get("settings") or []})
        words = [str(i["request"]) for i in follows if i.get("request")]
        held_limits: dict[str, Any] = {}
        for item in follows:
            for how, ids in (item.get("limits") or {}).items():
                held_limits[how] = sorted({*(held_limits.get(how) or []), *ids})
        before = next(
            (i["equipment_before"] for i in follows if i.get("equipment_before") is not None), None
        )
        agreed = next(
            (i["agreements_before"] for i in follows if i.get("agreements_before") is not None),
            None,
        )
        chosen = [i["choice"] for i in follows if i.get("choice")]
        agreed_to = [i["agreements_after"] for i in follows if i.get("agreements_after")]
        request = " / ".join(words)[: plan_changes.REQUEST_LIMIT] or None
        if equipment_plan.KEY in keys and (races or held_limits or len(keys) > 1):
            # On its own it adapts the coming days and leaves the season (#256).
            keys.remove(equipment_plan.KEY)
            out["equipment"] = plan_changes.follow(
                rt,
                settings=[equipment_plan.KEY],
                author=str(follows[-1].get("author") or "athlete"),
                today=now.astimezone(runner.zone(rt)).date(),
                equipment_before=before,
                request=request,
                # Races alone queue nothing; the other changes below do, once for all.
                queue=not (keys or held_limits),
            )
        out["follow"] = plan_changes.follow(
            rt,
            races=list(races.items()),
            settings=keys,
            limits=held_limits or None,
            author=str(follows[-1].get("author") or "athlete"),
            today=now.astimezone(runner.zone(rt)).date(),
            request=request,
            interrupted=stopped,
            equipment_before=before,
            agreements_before=agreed,
            agreements_after=agreed_to[-1] if agreed_to else None,
            choice={"before": chosen[0]["before"], "after": chosen[-1]["after"]}
            if chosen
            else None,
        )
    _audit(
        rt,
        now,
        RELEASED,
        {
            "items": len(items),
            "tools": out["tools"],
            "commits": out["commits"],
            "interrupted": doc.get("interrupted"),
            "follow": {k: (out["follow"] or {}).get(k) for k in ("revision", "queued", "error")},
        },
    )
    return out


def release_stale(rt, now: datetime | None = None) -> None:
    """Held changes with no revision left to wait for (the service restarted while one ran):
    the scheduler carries them out (``due``)."""
    from vibesynergy.query import plan_model

    now = now or utc_now()
    items = held(rt)
    if not items or busy(rt):
        return
    oldest = min(datetime.fromisoformat(str(i.get("at") or now.isoformat())) for i in items)
    if now - oldest < HELD_STALE:
        return  # the run that just ended releases them itself
    done = release(rt, now)
    if done.get("tools") and getattr(rt, "jobs", None) is not None:
        plan_model.mirror_soon(rt.jobs)
