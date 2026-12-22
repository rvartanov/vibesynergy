"""The current daily advice: one source for every view (#89).

The dashboard, the coach page, ``vibesynergy_today``, the MCP and the mail all read the
advice for a day from ``resolve`` (or ``current``, which computes the rules first). They
can no longer differ.

The setting "Daily advice" (``prefs["daily_advice"]``):

- ``ai`` (default): the newest **valid** AI advice for the day decides everything: the
  colour, the safety level, the reasons and the text. Valid means it carries a safety
  outcome that passes the output contract (``contract.check_safety``) and the runner did
  not mark it invalid. Without one, the rules' advice is shown with a reason from the
  fixed list ``REASONS``.
- ``rules``: the fixed rules only, no AI.
- ``off``: no daily advice.

More than one AI coach (#118): only the primary AI coach's entry (and the athlete's own
agent's, written on his request) is the daily advice. An advisory AI coach's entry for the
day (``meta.harness.role == "advisory"``) is a **second opinion**: it is listed beside the
advice in the same day thread (``second_opinions``) and flagged where it differs from the
primary in the safety level or a session decision. The primary has the last word unless
the athlete chooses; it gets the second opinions in its next run (context block
``coach_team``).

One exception to "everything from the AI" stays fixed: the autonomous coach runner can
never soften the hard rules (illness, a red-flag note, an injury that changes how you
move, a complaint getting worse; ``safety_floor.HARD_RULES``). Pain scores (``pain_7``,
``pain_scoped``, #328) are signals the AI coach weighs: it may go milder with its
reason. The hard rules are enforced where the runner writes
(``contract.check_safety``); a write over MCP is the athlete's own and exempt.

A hard rule that fires after the AI wrote its advice is a new signal: a new AI run is
queued at once (``schedule.enqueue_advice``), the AI advice stays on the page marked as
updating, and the rules take over (reason ``new_signal``) only when that run fails or
cannot run.

Shadow: the rules keep computing beside the AI. Where the two differ (colour or safety
level) it is in ``differences`` for the page (under "Why this advice") and logged once per
day, entry and rules outcome (``audit_log`` action ``advice.shadow``), so it shows over time whether
the AI is too lenient and whether the fallback is any good.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import desc, insert, select

from vibesynergy.core.timeutil import today_in, utc_now
from vibesynergy.i18n import ENGLISH, Translator
from vibesynergy.query import safety_floor
from vibesynergy.query.coach_retract import not_retracted
from vibesynergy.store.schema import audit_log, coach_decision_log, coach_run

log = logging.getLogger(__name__)

MODES = ("ai", "rules", "off")
DEFAULT_MODE = "ai"
PREF = "daily_advice"

# The coach tasks whose entry is a daily advice (their contract carries ``safety``).
ADVICE_JOBS = ("morning", "evening", "injury", "checkin")
ADVICE_ENTRY_TYPES = ("morning", "evening", "note")
# The task a re-run (manual refresh, a new hard signal) uses: the day's advice.
RERUN_JOB = "morning"

# The fixed list of reasons the rules take over, in the athlete's words.
REASONS = {
    "no_run": "No advice from your AI coach yet today: the fixed rules give it.",
    "run_failed": "Your AI coach's run failed: the fixed rules give today's advice.",
    "contract": "Your AI coach's advice was incomplete: the fixed rules give it.",
    "ai_off": "The AI coach is off: the fixed rules give today's advice.",
    "unavailable": "AI budget used up or AI service unavailable: the fixed rules give "
    "today's advice.",
    "new_signal": "Something new came in after your AI coach's advice (pain, illness or a "
    "complaint): the fixed rules give it.",
    "limit": "New data came in and your AI coach reached today's maximum of updates: the "
    "fixed rules give the advice.",
}
UPDATING = {
    "new_signal": "Something new came in (pain, illness or a complaint); your AI coach is "
    "updating this advice.",
    "running": "New data came in; your AI coach is updating this advice.",
    "stale": "New data came in since this advice was written.",
    "waiting": "New data came in; your AI coach updates this advice in a few minutes.",
}
HEADLINES = {
    "green": "Well recovered",
    "amber": "Take it a bit easier",
    "red": "Rest or keep it very easy",
}
COLOUR_NAMES = {"green": "Green", "amber": "Amber", "red": "Red"}
_PROVIDER = re.compile(
    r"could not reach|rate limited|API error|API key|overloaded|local server|monthly_cap",
    re.IGNORECASE,
)


# --- the setting ---------------------------------------------------------------------------


def mode(rt) -> str:
    """The athlete's choice; ``ai`` when unset or unreadable."""
    from vibesynergy.portal import prefs

    data_dir = getattr(getattr(rt, "settings", None), "data_dir", None)
    if data_dir is None:
        return DEFAULT_MODE
    chosen = prefs.load(data_dir).get(PREF)
    return chosen if chosen in MODES else DEFAULT_MODE


# --- validity -------------------------------------------------------------------------------


def ai_safety(meta: dict | None) -> dict[str, Any] | None:
    """The AI's own safety outcome on an entry, when it is valid; else ``None``.

    Checked again on read, so an entry that slipped past (an older harness, a hand-edited
    row) never counts: "AI must always be right"."""
    from vibesynergy.coach_runner import contract

    meta = meta or {}
    if (meta.get("harness") or {}).get("valid") is False:
        return None
    try:
        return contract.check_safety(meta.get("safety"), None)
    except contract.ContractError:
        return None


def owns_safety(rt, meta: dict | None) -> bool:
    """The AI decides this entry's safety: AI mode and a valid outcome on it. Views that
    used to put the rules' safety line beside the coach's words leave it out then."""
    return mode(rt) == "ai" and ai_safety(meta) is not None


# --- reading ---------------------------------------------------------------------------------


def entry_target(entry: dict[str, Any]) -> date | None:
    """The day a daily-advice entry is for (#90): ``meta.harness.target`` when the harness
    recorded it, else its ``for_date``, and the day after for an evening entry (the review
    of a day gives the advice for the next)."""
    harness = (entry.get("meta") or {}).get("harness") or {}
    try:
        if harness.get("target"):
            return date.fromisoformat(str(harness["target"]))
    except ValueError:
        pass
    day = entry.get("for_date")
    if isinstance(day, str):
        day = date.fromisoformat(day)
    if day is None:
        return None
    return day + timedelta(days=1) if entry.get("entry_type") == "evening" else day


def _entries(rt, day: date, *, second: bool = False) -> list[dict[str, Any]]:
    """The coach entries that are a daily advice for ``day`` (they carry ``meta.safety``
    or claim a daily-advice task), newest first: every version of that day's advice.
    ``second`` gives the advisory AI coaches' entries for that day instead (#118)."""
    with rt.engine.connect() as conn:
        rows = (
            conn.execute(
                select(coach_decision_log)
                .where(
                    coach_decision_log.c.subject_id == 1,
                    coach_decision_log.c.for_date.in_((day, day - timedelta(days=1))),
                    coach_decision_log.c.entry_type.in_(ADVICE_ENTRY_TYPES),
                    not_retracted(),
                )
                .order_by(desc(coach_decision_log.c.id))
                .limit(80)
            )
            .mappings()
            .all()
        )
    out = []
    for row in rows:
        if not is_advice_entry(dict(row)):
            continue  # a plain note is no daily advice
        if entry_target(dict(row)) != day:
            continue
        if is_second_opinion(row) != second:
            continue  # an advisory AI coach's entry is never the daily advice (#118)
        out.append(dict(row))
    return out


# --- second opinions (#118) -------------------------------------------------------------------


def is_second_opinion(entry: Any) -> bool:
    """Written by an advisory AI coach (``meta.harness.role``, set when it was written):
    shown beside the daily advice in the same day thread, never as the advice itself."""
    meta = dict(entry).get("meta")
    return ((meta or {}).get("harness") or {}).get("role") == "advisory"


def _disagreement(
    opinion: dict[str, Any], primary: dict[str, Any] | None, level: str | None
) -> list[dict[str, Any]]:
    """Where a second opinion differs from the primary on what counts: the safety level
    or the decision on a session both name. Wording and colour alone are no disagreement."""
    out: list[dict[str, Any]] = []
    theirs = ai_safety(opinion.get("meta")) or {}
    if theirs.get("level") and level and theirs["level"] != level:
        out.append({"field": "safety_level", "primary": level, "advisory": theirs["level"]})
    if primary is not None:
        mine, other = _decisions(primary), _decisions(opinion)
        changes = [
            {"title": mine[t][0], "primary": mine[t][1], "advisory": other[t][1]}
            for t in sorted(set(mine) & set(other))
            if mine[t][1] != other[t][1]
        ]
        if changes:
            out.append({"field": "sessions", "changes": changes})
    return out


def second_opinions(
    rt, day: date, primary: dict[str, Any] | None = None, level: str | None = None
) -> list[dict[str, Any]]:
    """The advisory AI coaches' entries for ``day``, the newest per author, each with where
    it differs from the primary (``differences``, ``disagrees``). ``primary`` is the entry
    that is the daily advice, when there is one; ``level`` the safety level shown."""
    seen: set[str] = set()
    out = []
    for entry in _entries(rt, day, second=True):
        if entry["author"] in seen:
            continue
        seen.add(entry["author"])
        meta = entry.get("meta") or {}
        safety = ai_safety(meta) or {}
        differences = _disagreement(entry, primary, level)
        out.append(
            {
                **_entry_info(entry),
                "author": entry["author"],
                "author_name": meta.get("author_name"),
                "advice": _summary(entry),
                "colour": safety.get("colour"),
                "safety_level": safety.get("level"),
                "reasons": list(safety.get("reasons") or []),
                "sessions": [
                    {"title": title, "decision": decision}
                    for title, decision in _decisions(entry).values()
                ],
                "differences": differences,
                "disagrees": bool(differences),
            }
        )
    return out


def thread_opinions(rt, day: date) -> list[dict[str, Any]]:
    """The second opinions for ``day`` held against the newest valid advice of the primary
    AI coach, from the stored entries alone (no rules computed): for the notice under
    Waiting for you and the primary's next run."""
    primary = next((e for e in _entries(rt, day) if ai_safety(e.get("meta")) is not None), None)
    level = (ai_safety(primary.get("meta")) or {}).get("level") if primary else None
    return second_opinions(rt, day, primary, level)


def target_day(job: str, run_day: date) -> date:
    """The day a daily-advice run is about: the evening run prepares tomorrow, every other
    advice run (morning, a refresh, a pain or check-in reaction, a new signal) its own day.
    A run's failure only ever affects the advice for this day."""
    return run_day + timedelta(days=1) if job == "evening" else run_day


# --- one label for every advice (#138, #147) ---------------------------------------------------
#
# An advice is named after the day it is for, never the day its run was: the evening run of
# Friday writes "Advice for tomorrow - Sat 21-11-2026". When and why a version came is said in
# the athlete's words ("Updated 13:48, after your ride"), never with the runner's task.
# The notice, the push, the mail, the report page, the Coach page, the start page and the
# MCP all read it from one view (``query.advice_view``), so they cannot differ.

DAY_LABELS = {
    "today": "Advice for today \u2013 {day}",
    "tomorrow": "Advice for tomorrow \u2013 {day}",
    "yesterday": "Advice for yesterday \u2013 {day}",
    "other": "Advice for {day}",
}


def is_advice_entry(entry: dict[str, Any]) -> bool:
    """A coach entry that is a version of a daily advice (the same choice as ``_entries``):
    a morning or evening entry, or a note that carries a safety outcome or claims a
    daily-advice task. A second opinion counts too: it is about the same day."""
    if entry.get("entry_type") not in ADVICE_ENTRY_TYPES:
        return False
    meta = entry.get("meta") or {}
    task = (meta.get("harness") or {}).get("task")
    plain_note = entry["entry_type"] == "note" and meta.get("safety") is None
    return not (plain_note and task not in ADVICE_JOBS)


def advice_day(entry: dict[str, Any]) -> date | None:
    """The day an entry's advice is for, or ``None`` for an entry that is no daily advice."""
    return entry_target(entry) if is_advice_entry(entry) else None


def entry_job(entry: dict[str, Any]) -> str | None:
    """The daily-advice task that wrote the entry (morning, evening, checkin, injury), or
    ``None`` when it does not say (an entry an AI coach wrote over MCP without a task)."""
    task = ((entry.get("meta") or {}).get("harness") or {}).get("task")
    return task if task in ADVICE_JOBS else None


def day_label(day: date, today: date, tr: Translator = ENGLISH) -> str:
    """The label "Advice for tomorrow - Sat 21-11-2026": the day the advice is for, said from
    ``today``."""
    from vibesynergy.core.user_datetime import format_user_short_day

    shift = (day - today).days
    which = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(shift, "other")
    return tr(DAY_LABELS[which], day=format_user_short_day(day, tr.lang))


def upcoming(rt, today: date, *, tr: Translator = ENGLISH) -> dict[str, Any] | None:
    """Tomorrow's advice on today's start page (#138), once an AI coach wrote it (the
    evening run, #90): the same advice the notice names and the page for tomorrow shows
    (``resolve``), in short, with its view (``advice_view``). ``None`` while there is
    none, outside AI mode, or when the rules would give tomorrow's advice (nothing of the
    AI coach to point at yet)."""
    from vibesynergy.query import advice_view

    if rt is None or mode(rt) != "ai":
        return None
    day = today + timedelta(days=1)
    entries = _entries(rt, day)
    if not any(ai_safety(e.get("meta")) is not None for e in entries):
        return None
    try:
        # The same call as the dashboard's (``current``): the same colour and words.
        found = current(rt, day, tr=tr, trigger=False)
    except RuntimeError:  # no advice to show: neither the AI coach's nor the rules'
        return None
    if found.get("source") != "ai" or not found.get("entry"):
        return None
    entry = next(e for e in entries if e["id"] == found["entry"]["id"])
    shown = advice_view.view(rt, entry, tr, today=today) or {}
    return {
        "date": day.isoformat(),
        "level": found["level"],
        "colour": colour_name(found["level"], tr),
        "headline": found["headline"],
        "advice": found["advice"],
        "entry_id": entry["id"],
        "at": found["entry"]["at"],
        "label": shown.get("label"),
        "stamp": shown.get("stamp"),
        "view": shown or None,
        "link": f"#/coach/report/{int(entry['id'])}",
    }


def _runs(rt, day: date) -> list[dict[str, Any]]:
    """The daily-advice runs whose target day is ``day``, newest first."""
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(coach_run)
            .where(
                coach_run.c.for_date.in_((day, day - timedelta(days=1))),
                coach_run.c.job.in_(ADVICE_JOBS),
            )
            .order_by(desc(coach_run.c.started_at), desc(coach_run.c.id))
        ).mappings()
        return [dict(r) for r in rows if target_day(r["job"], r["for_date"]) == day]


def _pending(rt, day: date, run_key: str | None = None) -> bool:
    """A daily-advice run for ``day`` waits in the job queue (not claimed yet)."""
    from vibesynergy.coach_runner import schedule
    from vibesynergy.store.schema import job as job_table

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table.c.payload).where(
                job_table.c.kind == schedule.JOB,
                job_table.c.status.in_(("queued", "running")),
            )
        ).all()
    for (payload,) in rows:
        payload = payload or {}
        name = payload.get("job")
        try:
            run_day = date.fromisoformat(str(payload.get("for_date")))
        except ValueError:
            continue
        if name not in ADVICE_JOBS or target_day(name, run_day) != day:
            continue
        if run_key is None or payload.get("run_key") == run_key:
            return True
    return False


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _run_reason(run: dict[str, Any]) -> str:
    if run["status"] == "budget":
        return "unavailable"
    error = str(run.get("error") or "")
    if error.startswith("output contract"):
        return "contract"
    if _PROVIDER.search(error):
        return "unavailable"
    return "run_failed"


def _runner(rt) -> tuple[bool, bool]:
    """(active, over budget) for the coach runner."""
    try:
        from vibesynergy.coach_runner import runner
        from vibesynergy.coach_runner import settings as runner_settings

        cfg = runner_settings.load(rt)
    except Exception:
        return False, False
    if not (cfg.enabled and cfg.api_key_set):
        return False, False
    try:
        return True, runner.over_budget(rt, cfg)
    except Exception:
        return True, False


def _rules_view(rules: dict[str, Any] | None) -> dict[str, Any] | None:
    if not rules:
        return None
    return {
        "level": rules.get("level"),
        "safety_level": rules.get("safety_level"),
        "rules": list(rules.get("rules") or []),
        "headline": rules.get("headline"),
        "advice": rules.get("advice"),
        "reasons": list(rules.get("reasons") or []),
        "sports": dict(rules.get("sports") or {}),
    }


def _text(headline: str, reasons: list[str], advice: str) -> str:
    shown = [r.rstrip(". ") for r in reasons if r]
    return f"{headline}: {', '.join(shown)}. {advice}" if shown else f"{headline}. {advice}"


def _summary(entry: dict[str, Any]) -> str:
    return (str(entry.get("text") or "").strip().split("\n") or [""])[0].strip()


def _entry_info(entry: dict[str, Any]) -> dict[str, Any]:
    harness = (entry.get("meta") or {}).get("harness") or {}
    at = _aware(entry["at"]) if entry.get("at") else None
    return {
        "id": entry["id"],
        "entry_type": entry["entry_type"],
        "for_date": entry["for_date"].isoformat() if entry.get("for_date") else None,
        "at": at.isoformat() if at else None,
        "via": harness.get("via"),
        "task": harness.get("task"),
        # The run that wrote it (#138): the subtitle beside the day label.
        "job": entry_job(entry),
        "model": (entry.get("meta") or {}).get("model_id"),
        # Why this version was made (#90): the trigger and what came in before it.
        "trigger": harness.get("trigger"),
        "changes": list(harness.get("changes") or []),
        # What changes against the version before and why, in the AI coach's words (#115).
        "changed_because": changed_because(entry),
    }


def changed_because(entry: dict[str, Any]) -> dict[str, Any] | None:
    """The AI coach's own ``{"previous", "reason"}`` on a later version of a day's advice
    (#115), as checked by the output contract; ``None`` on a first version."""
    found = (entry.get("meta") or {}).get("changed_because")
    if not isinstance(found, dict) or not str(found.get("reason") or "").strip():
        return None
    return {"previous": found.get("previous"), "reason": str(found["reason"]).strip()}


# --- versions (#90) ----------------------------------------------------------------------------


def _decisions(entry: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Per session (lower-cased title): the title as written and the decision."""
    sessions = (entry.get("meta") or {}).get("sessions") or []
    out = {}
    for item in sessions:
        if isinstance(item, dict) and item.get("title"):
            title = str(item["title"]).strip()
            out[title.lower()] = (title, str(item.get("decision") or ""))
    return out


def compare(older: dict[str, Any] | None, newer: dict[str, Any]) -> list[dict[str, Any]]:
    """What really changed between two versions of a day's advice: the colour, the safety
    level, or a session decision. Wording alone is no change."""
    if older is None:
        return []
    old_safety = ai_safety(older.get("meta")) or {}
    new_safety = ai_safety(newer.get("meta")) or {}
    out: list[dict[str, Any]] = []
    if old_safety.get("colour") != new_safety.get("colour"):
        out.append(
            {"field": "colour", "from": old_safety.get("colour"), "to": new_safety.get("colour")}
        )
    if old_safety.get("level") != new_safety.get("level"):
        out.append(
            {
                "field": "safety_level",
                "from": old_safety.get("level"),
                "to": new_safety.get("level"),
            }
        )
    before, after = _decisions(older), _decisions(newer)

    def decision(found: dict[str, tuple[str, str]], key: str) -> str | None:
        return found[key][1] if key in found else None

    changed = sorted(
        t for t in set(before) | set(after) if decision(before, t) != decision(after, t)
    )
    if changed:
        # The titles as written and, per session, what it was and what it is now (#108).
        out.append(
            {
                "field": "sessions",
                "sessions": [(after.get(t) or before[t])[0] for t in changed],
                "changes": [
                    {
                        "title": (after.get(t) or before[t])[0],
                        "from": decision(before, t),
                        "to": decision(after, t),
                    }
                    for t in changed
                ],
            }
        )
    return out


def versions(entries: list[dict[str, Any]], tr: Translator = ENGLISH) -> list[dict[str, Any]]:
    """Every version of a day's advice, newest first, with what really changed against
    the valid version before it. Invalid versions are listed, marked, and never compared.

    This is the day thread (#115), the same list on the start page, the Coach page, the
    report page, ``vibesynergy_today`` and ``vibesynergy_coach_entries``: ``version`` numbers the
    valid versions from 1 (the oldest), ``status`` is ``current`` (the newest valid one),
    ``replaced`` (with ``replaced_by``) or ``invalid``, and ``changed_because`` is the AI
    coach's own reason for a later version."""
    from vibesynergy.query import advice_view

    valid = [e for e in entries if ai_safety(e.get("meta")) is not None]
    numbers = {e["id"]: n for n, e in enumerate(sorted(valid, key=lambda e: e["id"]), start=1)}
    current = valid[0]["id"] if valid else None
    out = []
    for entry in entries:
        safety = ai_safety(entry.get("meta"))
        older = next((v for v in valid if v["id"] < entry["id"]), None) if safety else None
        newer = [v["id"] for v in valid if v["id"] > entry["id"]]
        if safety is None:
            status = "invalid"
        elif entry["id"] == current:
            status = "current"
        else:
            status = "replaced"
        out.append(
            {
                **_entry_info(entry),
                "valid": safety is not None,
                "version": numbers.get(entry["id"]),
                "of": len(valid),
                "status": status,
                "replaced_by": min(newer) if safety is not None and newer else None,
                "colour": (safety or {}).get("colour"),
                "safety_level": (safety or {}).get("level"),
                "headline": tr(HEADLINES[safety["colour"]]) if safety else None,
                "advice": _summary(entry),
                "differences": compare(older, entry) if safety else [],
                "first": safety is not None and older is None,
                # Why this version came, in the athlete's words (#147).
                "why": advice_view.why_text(
                    advice_view.why_keys(entry, first=safety is not None and older is None), tr
                ),
            }
        )
    return out


# --- the day thread (#115) --------------------------------------------------------------------


def previous_version(
    rt, day: date, *, key: str | None = None, author: str | None = None
) -> dict[str, Any] | None:
    """The current valid version of ``day``'s advice that a new version would replace, or
    ``None`` when there is none yet. A retry of the same write (its own idempotency key,
    with or without the author suffix) is not its own previous version."""
    from vibesynergy.mcp import roles

    entries = _entries(rt, day)
    listed = versions(entries)
    retry = {key, f"{key}-{roles.key_suffix(author)}"} if key and author else set()
    for entry in entries:
        if ai_safety(entry.get("meta")) is None:
            continue
        if entry.get("author") == author and entry.get("idempotency_key") in retry:
            continue
        found = next((v for v in listed if v["id"] == entry["id"]), {})
        return {
            "id": entry["id"],
            "at": found.get("at"),
            "version": found.get("version"),
            "colour": found.get("colour"),
            "safety_level": found.get("safety_level"),
            "advice": _summary(entry),
            "sessions": [
                {"title": title, "decision": decision}
                for title, decision in _decisions(entry).values()
            ],
        }
    return None


def newest_version(rt, day: date) -> dict[str, Any] | None:
    """The stored advice that is current for ``day``, or None: the entry alone, without
    computing the rules."""
    entries = _entries(rt, day)
    current = next((v["id"] for v in versions(entries) if v["status"] == "current"), None)
    return next((e for e in entries if e["id"] == current), None)


def version_state(rt, entry_id: int) -> dict[str, Any] | None:
    """Where one stored entry stands in its day thread: ``{"date", "version", "of",
    "status", "current_id", "replaced_by"}``; ``None`` for an entry that is no daily
    advice version (a weekly report, a second opinion). Raises ``LookupError`` when the
    entry is not stored."""
    with rt.engine.connect() as conn:
        row = (
            conn.execute(select(coach_decision_log).where(coach_decision_log.c.id == entry_id))
            .mappings()
            .first()
        )
    if row is None:
        raise LookupError("no such coach entry")
    entry = dict(row)
    day = entry_target(entry)
    if day is None or is_second_opinion(entry):
        return None
    listed = versions(_entries(rt, day))
    found = next((v for v in listed if v["id"] == entry_id), None)
    if found is None:
        return None
    current = next((v["id"] for v in listed if v["status"] == "current"), None)
    return {
        "date": day.isoformat(),
        "version": found["version"],
        "of": found["of"],
        "status": found["status"],
        "current_id": current,
        "replaced_by": found["replaced_by"],
    }


def announce(rt, entry_id: int) -> list[str]:
    """The notice for a daily advice version an AI coach wrote over MCP (#115): the same
    one per day as the runner's (``report.send``), and only on a real change; a version
    that only rewords points the day's notice at itself without a push. Returns the
    channels used."""
    from vibesynergy.coach_runner import report

    entry = report.stored(rt, entry_id)
    if entry is None or is_second_opinion(entry) or ai_safety(entry.get("meta")) is None:
        return []
    day = entry_target(entry)
    if day is None or entry.get("for_date") is None:
        return []
    task = ((entry.get("meta") or {}).get("harness") or {}).get("task")
    job = (
        task
        if task in ADVICE_JOBS
        else "evening"
        if entry["entry_type"] == "evening"
        else "morning"
    )
    quiet = not real_change(rt, day, entry)
    return report.send(rt, job, entry["for_date"], entry, advice_day=day, quiet=quiet)


def thread(rt, day: date) -> dict[str, Any]:
    """The day thread for ``day`` from the stored entries alone (no rules computed): every
    version with its replies, oldest first, and the second opinions. For the AI coach's
    context (block ``day_thread``) and the consistency check."""
    from vibesynergy.query import coach_replies

    entries = _entries(rt, day)
    listed = versions(entries)
    replies = coach_replies.for_entries(rt.engine, [e["id"] for e in entries])
    return {
        "date": day.isoformat(),
        "versions": [
            {
                **v,
                "author": e.get("author"),
                "role": ((e.get("meta") or {}).get("harness") or {}).get("role"),
                "sessions": [
                    {"title": title, "decision": decision}
                    for title, decision in _decisions(e).values()
                ],
                "replies": [
                    {
                        "reply_id": r["id"],
                        "at": r["at"],
                        "text": r["text"],
                        "by_coach": r["by_coach"],
                    }
                    for r in replies.get(e["id"], [])
                ],
            }
            for v, e in reversed(list(zip(listed, entries, strict=True)))
        ],
        "second_opinions": thread_opinions(rt, day),
    }


def real_change(rt, day: date, entry: dict[str, Any]) -> bool:
    """A new version for ``day`` worth a push or a mail (#147, ``advice_view.notable``): the
    first version, another colour, a stricter safety level, or a session decision the
    athlete acts on. A version that only reports (a session done) or rewords is quiet."""
    from vibesynergy.query import advice_view

    older = [
        e
        for e in _entries(rt, day)
        if e["id"] < entry["id"] and ai_safety(e.get("meta")) is not None
    ]
    return bool(advice_view.notable(older, entry))


def _new_hard(entry: dict[str, Any], rules: dict[str, Any] | None) -> list[str]:
    """Hard rules that fire now and did not when the AI wrote: a new signal."""
    if not rules:
        return []
    now = set(rules.get("rules") or []) & safety_floor.HARD_RULES
    if not now:
        return []
    floor = ((entry.get("meta") or {}).get("harness") or {}).get("rules_floor")
    # Without the rules' outcome at the write, it cannot be shown that the AI saw them.
    seen = set((floor or {}).get("rules") or [])
    return sorted(now - seen)


def _differences(ai: dict[str, Any], rules: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not rules:
        return []
    out = []
    if ai["level"] != rules.get("level"):
        out.append({"field": "colour", "ai": ai["level"], "rules": rules.get("level")})
    if ai["safety_level"] != rules.get("safety_level"):
        out.append(
            {"field": "safety_level", "ai": ai["safety_level"], "rules": rules.get("safety_level")}
        )
    return out


def _shadow_log(rt, day: date, entry_id: int, ai: dict, rules: dict, diffs: list) -> None:
    """One audit row per day, AI entry and rules outcome where the two differ."""
    target = f"{day.isoformat()}:{entry_id}:{rules.get('safety_level')}:" + "+".join(
        sorted(rules.get("rules") or [])
    )
    lenient = None
    if ai.get("safety_level") in safety_floor.LEVELS and rules.get("safety_level") in (
        safety_floor.LEVELS
    ):
        lenient = safety_floor.rank(ai["safety_level"]) < safety_floor.rank(rules["safety_level"])
    try:
        with rt.engine.begin() as conn:
            seen = conn.scalar(
                select(audit_log.c.id)
                .where(audit_log.c.action == "advice.shadow", audit_log.c.target == target)
                .limit(1)
            )
            if seen is not None:
                return
            conn.execute(
                insert(audit_log).values(
                    at=utc_now(),
                    actor="daily_advice",
                    action="advice.shadow",
                    target=target,
                    outcome="lenient" if lenient else "stricter" if lenient is False else "other",
                    detail={
                        "date": day.isoformat(),
                        "entry_id": entry_id,
                        "ai": {"colour": ai.get("level"), "level": ai.get("safety_level")},
                        "rules": {
                            "colour": rules.get("level"),
                            "level": rules.get("safety_level"),
                            "rules": list(rules.get("rules") or []),
                        },
                        "differences": diffs,
                    },
                )
            )
        log.info(
            "daily advice %s: AI %s/%s, rules %s/%s (%s)",
            day,
            ai.get("level"),
            ai.get("safety_level"),
            rules.get("level"),
            rules.get("safety_level"),
            ", ".join(rules.get("rules") or []) or "no rule",
        )
    except Exception:  # the advice must still answer; the log is the shadow
        log.debug("logging the advice difference failed", exc_info=True)


def resolve(
    rt,
    day: date,
    rules: dict[str, Any] | None,
    *,
    tr: Translator = ENGLISH,
    allow_ai: bool = True,
    trigger: bool = True,
) -> dict[str, Any]:
    """The advice for ``day`` (``_resolve``), with the advisory AI coaches' second opinions
    for that day beside it (#118): ``second_opinions``, each flagged where it differs from
    the advice shown in safety level or a session decision. Only in AI mode."""
    base = _resolve(rt, day, rules, tr=tr, allow_ai=allow_ai, trigger=trigger)
    base["second_opinions"] = []
    # The one label of this advice (#138): the day it is for, said from today.
    settings = getattr(rt, "settings", None)
    base["label"] = day_label(day, today_in(settings.timezone), tr) if settings else None
    # The one view of the advice shown (#147): its label, when and why it came, and the
    # colour or "done for today". ``None`` while the fixed rules give the advice.
    base["view"] = None
    if rt is None or base.get("mode") != "ai":
        return base
    try:
        shown = (base.get("entry") or {}).get("id") if base.get("source") == "ai" else None
        primary = next((e for e in _entries(rt, day) if e["id"] == shown), None) if shown else None
        base["second_opinions"] = second_opinions(rt, day, primary, base.get("safety_level"))
    except Exception:  # the advice must still answer
        log.exception("reading the second opinions failed")
        primary = None
    if primary is not None:
        from vibesynergy.query import advice_view

        try:
            base["view"] = advice_view.view(rt, primary, tr)
        except Exception:  # the advice must still answer
            log.exception("building the advice view failed")
    return base


def _resolve(
    rt,
    day: date,
    rules: dict[str, Any] | None,
    *,
    tr: Translator = ENGLISH,
    allow_ai: bool = True,
    trigger: bool = True,
) -> dict[str, Any]:
    """The advice for ``day``. ``rules`` is the rules' verdict for that day
    (``dashboard.rules_verdict``), or ``None`` when it could not be computed.

    ``allow_ai`` false shows the rules without the AI's words (a share link that does not
    share the coach). ``trigger`` false never queues a run (tests, a read that must not
    create work)."""
    chosen = mode(rt) if rt is not None else "rules"
    if not allow_ai and chosen == "ai":
        chosen = "rules"
    base: dict[str, Any] = {
        "date": day.isoformat(),
        "mode": chosen,
        "source": None,
        "level": None,
        "safety_level": None,
        "headline": None,
        "advice": None,
        "reasons": [],
        "text": None,
        "fallback": None,
        "updating": None,
        "entry": None,
        "rules": _rules_view(rules),
        "differences": [],
        "override_reason": None,
        "versions": [],
        # Per complaint (#328): what a complaint restricts and why, from the rules. Shown
        # beside any advice, the AI coach's too: the AI may not soften a scoped refusal.
        "restrictions": list((rules or {}).get("restrictions") or []),
    }
    if chosen == "off":
        base["off_text"] = tr("Daily advice is off. Turn it on in Settings → System.")
        return base
    if chosen == "rules" or rt is None:
        return _from_rules(base, rules, None, tr)

    entries = _entries(rt, day)
    base["versions"] = versions(entries, tr)
    valid = next((e for e in entries if ai_safety(e.get("meta")) is not None), None)
    runs = _runs(rt, day)
    active, over = _runner(rt)
    after = [r for r in runs if valid is None or _aware(r["started_at"]) > _aware(valid["at"])]
    newest = after[0] if after else None

    waiting = _pending(rt, day) and (newest is None or newest["status"] != "running")
    if waiting:
        newest = {"status": "queued", "started_at": utc_now()}
    if valid is None:
        if entries and newest is None:
            reason = "contract"
        elif newest is not None and newest["status"] in ("queued", "running"):
            reason = "no_run"
            base["updating"] = {"kind": "running", "text": tr(UPDATING["running"])}
        elif newest is not None and newest["status"] in ("failed", "budget"):
            reason = _run_reason(newest)
        elif not active:
            reason = "ai_off"
        elif over:
            reason = "unavailable"
        elif entries:
            reason = "contract"
        else:
            reason = "no_run"
        return _from_rules(base, rules, reason, tr)

    # A newer daily-advice run that failed (a refresh, a pain or check-in reaction): the
    # update the day asked for did not come, so the rules take over with its reason.
    fresh = _new_hard(valid, rules)
    if newest is not None and newest["status"] in ("failed", "budget"):
        signal = fresh and newest.get("run_key") == rerun_key(day, fresh)
        return _from_rules(base, rules, "new_signal" if signal else _run_reason(newest), tr)

    safety = ai_safety(valid.get("meta")) or {}
    waiting = _waiting(rt, day) if active and not over else None
    if fresh:
        state = _rerun(rt, day, fresh, active=active, over=over, trigger=trigger)
        if state == "limit":
            return _from_rules(base, rules, "limit", tr)
        if state in ("failed", "unavailable"):
            return _from_rules(base, rules, "new_signal", tr)
        base["updating"] = {"kind": "new_signal", "text": tr(UPDATING["new_signal"])}
    elif newest is not None and newest["status"] in ("queued", "running"):
        base["updating"] = {"kind": "running", "text": tr(UPDATING["running"])}
    elif waiting is not None and waiting["limit"]:
        # New data the AI coach cannot see today: the rules have it (#90).
        return _from_rules(base, rules, "limit", tr)
    elif waiting is not None and not waiting["off"]:
        base["updating"] = {
            "kind": "waiting",
            "text": tr(UPDATING["waiting"]),
            "changes": waiting["changes"],
        }
    elif waiting is not None or _stale(rt, valid):
        base["updating"] = {"kind": "stale", "text": tr(UPDATING["stale"])}

    colour = safety["colour"]
    reasons = list(safety["reasons"])
    advice = _summary(valid)
    headline = tr(HEADLINES[colour])
    base.update(
        source="ai",
        level=colour,
        safety_level=safety["level"],
        headline=headline,
        advice=advice,
        reasons=reasons,
        text=_text(headline, reasons, advice),
        entry={
            **_entry_info(valid),
            # What really changed against the version before it (colour, level, sessions).
            "differences": next(
                (v["differences"] for v in base["versions"] if v["id"] == valid["id"]), []
            ),
        },
        override_reason=safety.get("override_reason"),
    )
    base["differences"] = _differences(base, rules)
    if base["differences"] and rules:
        _shadow_log(rt, day, valid["id"], base, rules, base["differences"])
    return base


def _from_rules(
    base: dict[str, Any], rules: dict[str, Any] | None, reason: str | None, tr: Translator
) -> dict[str, Any]:
    if not rules:
        raise RuntimeError("no advice: the rules could not be computed")
    base.update(
        source="rules",
        level=rules["level"],
        safety_level=rules["safety_level"],
        headline=rules["headline"],
        advice=rules["advice"],
        reasons=list(rules.get("reasons") or []),
        text=rules["text"],
        fallback={"reason": reason, "text": tr(REASONS[reason])} if reason else None,
    )
    return base


def _stale(rt, entry: dict[str, Any]) -> bool:
    """The entry was written before data that changed its inputs (needs_revision)."""
    from vibesynergy.query import coach, coach_workouts

    try:
        snap = coach.snapshot(rt.engine, timezone=rt.settings.timezone)
        found = coach_workouts.coach_entry_freshness(coach_workouts.coach_row(entry), snap, rt)
    except Exception:
        return False
    return found in ("needs_revision", "stale")


def _waiting(rt, day: date) -> dict[str, Any] | None:
    """New data since the newest advice run for ``day`` that no run is making a version
    for yet (``coach_runner.triggers``), unless it waits for the day's fixed run."""
    from vibesynergy.coach_runner import triggers

    found = triggers.pending(rt, day)
    if found is None or found["held"] or found["busy"] or found["seen"]:
        return None
    return found


def rerun_key(day: date, rules: list[str]) -> str:
    return f"signal-{day.isoformat()}-{'+'.join(sorted(rules))}"


def _rerun(rt, day: date, fresh: list[str], *, active: bool, over: bool, trigger: bool) -> str:
    """The new AI run for a hard signal: ``queued``, ``running``, ``done``, ``failed`` or
    ``unavailable`` (it cannot run). Queued at most once per day and set of signals."""
    from vibesynergy.coach_runner import handler, runner, schedule, triggers
    from vibesynergy.coach_runner import settings as runner_settings

    key = rerun_key(day, fresh)
    existing = runner.get_run(rt, RERUN_JOB, key)
    if existing is not None:
        # Done, and the signal is still not seen by a valid entry: the update did not come.
        return "running" if existing["status"] == "running" else "failed"
    if _pending(rt, day):
        return "queued"  # this run, or an update for new data (#90) that will see it
    if not active or over:
        return "unavailable"
    try:
        cfg = runner_settings.load(rt)
        if not handler.builtin_runs(cfg, RERUN_JOB):
            # The athlete's own AI agent writes the advice (#643): no API run is queued for
            # the signal; the agent gets it as ``coach.due`` and the rules speak until then.
            return "unavailable"
        if triggers.limit_reached(rt, cfg):
            return "limit"
    except Exception:
        log.debug("reading the advice limit failed", exc_info=True)
    try:
        today = today_in(rt.settings.timezone)
    except Exception:
        today = day
    if day != today:
        return "unavailable"  # the advice task writes for today only
    if trigger and getattr(rt, "jobs", None) is not None:
        try:
            schedule.enqueue_advice(rt, day, key, trigger="signal")
        except Exception:
            log.exception("queueing the advice run for a new signal failed")
            return "failed"
    return "queued"


def current(rt, day: date | None = None, *, tr: Translator = ENGLISH, **kwargs: Any) -> dict:
    """The current advice for ``day`` (default today), computing the rules first. The
    dashboard calls ``resolve`` with the rules it already has; the result is the same."""
    from vibesynergy.query import dashboard

    day = day or today_in(rt.settings.timezone)
    try:
        rules = dashboard.rules_verdict(rt, day, tr=tr)
    except Exception:
        log.exception("the rules' advice could not be computed")
        rules = None
    return resolve(rt, day, rules, tr=tr, **kwargs)


def colour_name(level: str | None, tr: Translator = ENGLISH) -> str:
    return tr(COLOUR_NAMES[level]) if level in COLOUR_NAMES else ""


# --- the manual refresh -----------------------------------------------------------------------


def refresh(rt, *, now: datetime | None = None) -> dict[str, Any]:
    """The dashboard's "Update advice": sync every source (today), then one AI advice run
    that waits for those syncs. Without the AI (setting, runner off) only the syncs run.

    Returns ``{"key", "sync": {source: job id}, "ai": bool, "reason"}``; the page follows
    it with ``refresh_status``."""
    from vibesynergy.coach_runner import schedule
    from vibesynergy.core.timeutil import Window

    now = now or utc_now()
    day = today_in(rt.settings.timezone)
    span = Window(day, day)
    sync: dict[str, int | None] = {}
    for sid in rt.registry.enabled_ids():
        payload = {"source": sid, "dataset": None, "window": str(span)}
        sync[sid] = rt.jobs.enqueue(
            "sync", payload, priority=10, dedupe_key=f"sync:{sid}:None:{span}"
        )
    key = f"refresh-{now.strftime('%Y%m%dT%H%M%S')}"
    reason = None
    chosen = mode(rt)
    active, over = _runner(rt)
    if chosen != "ai":
        reason = "rules" if chosen == "rules" else "off"
    elif not active:
        reason = "ai_off"
    elif over:
        reason = "unavailable"
    ai = reason is None
    if ai:
        ids = [i for i in sync.values() if i]
        schedule.enqueue_advice(rt, day, key, trigger="manual", wait_for=ids, now=now)
    return {"key": key, "date": day.isoformat(), "sync": sync, "ai": ai, "reason": reason}


def refresh_status(rt, key: str, sync_ids: list[int]) -> dict[str, Any]:
    """Where a refresh is: the syncs (done of total, failed sources) and the AI run
    (``waiting``, ``running``, ``done``, ``failed``, ``budget`` or ``None`` without AI)."""
    from vibesynergy.coach_runner import runner, schedule
    from vibesynergy.store.schema import job as job_table

    if not re.fullmatch(r"refresh-\d{8}T\d{6}", key or ""):
        raise ValueError("unknown refresh")
    with rt.engine.connect() as conn:
        rows = (
            conn.execute(
                select(job_table.c.id, job_table.c.status, job_table.c.payload).where(
                    job_table.c.id.in_([int(i) for i in sync_ids][:20])
                )
            ).all()
            if sync_ids
            else []
        )
        queued = conn.execute(
            select(job_table.c.status).where(
                job_table.c.dedupe_key == schedule.dedupe_key(RERUN_JOB, key)
            )
        ).first()
    busy = [r for r in rows if r.status in ("queued", "running")]
    failed = [(r.payload or {}).get("source") for r in rows if r.status == "dead"]
    found = runner.get_run(rt, RERUN_JOB, key)
    if found is not None:
        run = found["status"]
    elif queued is not None:
        run = "failed" if queued.status == "dead" else "waiting"
    else:
        run = None
    return {
        "key": key,
        "sync": {"total": len(rows), "done": len(rows) - len(busy), "failed": failed},
        "run": run,
        "finished": not busy and run not in ("waiting", "running"),
    }
