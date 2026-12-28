"""One coach run: prompt, tool loop, budget, report, audit.

A run is one row in ``coach_run`` keyed by (job, run_key): the local date for the morning,
evening and weekly jobs, the event id for an insight. A finished row is never run again; a
crash or a transient API error leaves it retryable once (``MAX_ATTEMPTS``). Usage and cost
are written after every model turn, so the monthly total also counts a run that died.

Budget: no token limit of its own (#382 step 3c; ``max_output_tokens`` in config.toml sets a
total), the loop guard (``guards``), ``max_turns`` as a last-resort backstop, and the monthly
cap. The cap is read fresh before every model call; at 80 % and 100 % of it VibeSynergy
warns once per month by mail and in the log, and at 100 % runs stop until the next month or
a higher cap.

Logging: INFO only says which job ran, how it ended, tokens and cost. Prompts, replies,
tool arguments and results never go to the log or the audit log.
"""

from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert, select, update

from vibesynergy import ai_view, alerts, i18n
from vibesynergy.coach_runner import (
    REPORT_JOBS,
    caching,
    contact,
    context,
    contract,
    fallback,
    full_ai,
    guards,
    handler,
    pricing,
    prompts,
    registry,
    report,
    restart,
    task_tools,
)
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.fallback import FallbackClient
from vibesynergy.coach_runner.model import (
    CONTEXT_FULL,
    PLAN,
    AnthropicClient,
    ModelClient,
    ModelError,
    OpenAIClient,
    OpenAICompatClient,
    ResponsesClient,
    request_options,
    token_failure,
)
from vibesynergy.coach_runner.model import capabilities as model_capabilities
from vibesynergy.coach_runner.tools import (
    COACH_SCOPES,
    INSIGHT_SCOPES,
    INSIGHT_TOOLS,
    ToolBox,
    insight_guard,
    kb_guard,
    replan_guard,
)
from vibesynergy.core.timeutil import utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.query import coach_replies
from vibesynergy.store.schema import audit_log, coach_decision_log, coach_run

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
ZONE = "Europe/Amsterdam"
WARN_AT = (80, 100)
ACTOR = "coach_runner"
RUNNER_AUTHOR = "client:coach-runner"
ENTRY_TYPES = registry.entry_types()
CHAT_TASK = "chat"


# A response cut at the model's output limit (#382 step 3c) is never kept as if it were
# whole: text goes on in the next turn, a cut tool call is redone in smaller steps (both
# bounded, ``guards``), and a run that still ends on a cut, before any of its tools wrote
# anything, fails to be retried.
NOTE_GO_ON = (
    "(Je antwoord werd afgebroken omdat het te lang werd. Ga precies verder waar het ophield, "
    "zonder te herhalen wat er al staat.)"
)
NOTE_SMALLER_STEPS = (
    "(Je vorige stap werd afgebroken omdat de tool-aanroep te groot werd en is niet "
    "uitgevoerd. Doe hetzelfde in kleinere stappen, met meer aanroepen die elk minder "
    "schrijven.)"
)

CUT_NOTES = (NOTE_GO_ON, NOTE_SMALLER_STEPS)


def with_note(message: dict[str, Any], note: str) -> dict[str, Any]:
    """A user message (the start, or tool results) with a short note added."""
    content = message.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
    return {**message, "content": [*blocks, {"type": "text", "text": note}]}


class RunnerError(Exception):
    """A run failed in a way the job queue should retry (``retry``) or not."""

    def __init__(self, message: str, *, retry: bool) -> None:
        super().__init__(message)
        self.retry = retry


@dataclass
class RunResult:
    status: str  # done, failed, budget, off, skipped
    run_id: int | None = None
    entry_id: int | None = None
    cost_usd: float = 0.0
    turns: int = 0
    stop: str | None = None
    error: str | None = None
    mailed: bool = False


def zone(rt) -> ZoneInfo:
    """The athlete's own time zone: the schedule, "today" and the budget month follow it."""
    configured = (rt.settings.coach_runner or {}).get("timezone")
    return ZoneInfo(str(configured or getattr(rt.settings, "timezone", None) or ZONE))


def month_start(rt, now: datetime) -> datetime:
    local = now.astimezone(zone(rt))
    first = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return first.astimezone(UTC)


def month_key(rt, now: datetime) -> str:
    return now.astimezone(zone(rt)).strftime("%Y-%m")


def usage(rt, now: datetime | None = None) -> dict[str, Any]:
    """Runs, tokens and estimated cost since the first of this (local) month."""
    now = now or utc_now()
    with rt.engine.connect() as conn:
        row = conn.execute(
            select(
                func.count(),
                func.coalesce(func.sum(coach_run.c.input_tokens), 0),
                func.coalesce(func.sum(coach_run.c.output_tokens), 0),
                func.coalesce(func.sum(coach_run.c.cache_write_tokens), 0),
                func.coalesce(func.sum(coach_run.c.cache_read_tokens), 0),
                func.coalesce(func.sum(coach_run.c.cost_usd), 0.0),
            ).where(coach_run.c.started_at >= month_start(rt, now), coach_run.c.turns > 0)
        ).one()
    return {
        "month": month_key(rt, now),
        "runs": int(row[0]),
        "input_tokens": int(row[1]),
        "output_tokens": int(row[2]),
        "cache_write_tokens": int(row[3]),
        "cache_read_tokens": int(row[4]),
        "cost_usd": round(float(row[5]), 4),
    }


def over_budget(rt, cfg, now: datetime | None = None) -> bool:
    return cfg.over_cap(usage(rt, now)["cost_usd"])


def check_budget(rt, cfg, now: datetime | None = None) -> int | None:
    """Warn once per month when spend passes 80 % and 100 % of the cap. Returns the level
    warned now, if any. With the limit off there is nothing to warn about."""
    if not cfg.monthly_cap_on:
        return None
    now = now or utc_now()
    spent = usage(rt, now)["cost_usd"]
    share = spent / cfg.monthly_cap_usd * 100 if cfg.monthly_cap_usd else 100
    reached = [level for level in WARN_AT if share >= level]
    if not reached:
        return None
    level = max(reached)
    state = runner_settings.state(rt)
    month = month_key(rt, now)
    warned = dict(state.get("warned") or {})
    if level in (warned.get(month) or []):
        return None
    warned[month] = sorted({*(warned.get(month) or []), *reached})
    state["warned"] = {k: v for k, v in warned.items() if k >= month}  # keep this month
    runner_settings.save_state(rt, state)
    log.warning(
        "coach runner: %d%% of the monthly limit used ($%.2f of $%.2f)",
        level,
        spent,
        cfg.monthly_cap_usd,
    )
    tr = i18n.translator(report.language(rt.settings, rt.engine))
    if level >= 100:
        subject = tr("Coach via API stopped: monthly limit reached")
        text = tr(
            "Your AI coach used ${spent} of the ${cap} monthly limit and pauses until next month. "
            "Raise the limit in Coach → Settings to continue now.",
            spent=f"{spent:.2f}",
            cap=f"{cfg.monthly_cap_usd:.2f}",
        )
    else:
        subject = tr("Coach via API: {level}% of the monthly limit used", level=level)
        text = tr(
            "Your AI coach used ${spent} of the ${cap} monthly limit. It keeps running until the "
            "limit is reached.",
            spent=f"{spent:.2f}",
            cap=f"{cfg.monthly_cap_usd:.2f}",
        )
    link = alerts.portal_url(rt, "#/coach/settings")
    alerts.deliver(rt, subject, f"{text}\n\n{link}".strip(), only=["email"])
    return level


# --- the run row ---------------------------------------------------------------------------


def get_run(rt, job: str, run_key: str) -> dict[str, Any] | None:
    with rt.engine.connect() as conn:
        row = conn.execute(
            select(coach_run).where(coach_run.c.job == job, coach_run.c.run_key == run_key)
        ).mappings()
        found = row.first()
        return dict(found) if found else None


def model_for(cfg, job: str) -> str:
    """The model this task runs on: its own choice in Settings → AI coach (#421)."""
    if job not in cfg.tasks:
        return (getattr(cfg, "models", None) or {}).get("coach") or ""
    return runner_settings.choice(cfg, job)["model"]


def provider_for(cfg, job: str) -> str:
    if job not in cfg.tasks:
        legacy = (getattr(cfg, "models", None) or {}).get("coach")
        return runner_settings.LEGACY_PROVIDER if legacy else ""
    return runner_settings.choice(cfg, job)["provider"]


def _claim(rt, job: str, run_key: str, for_date: date, trigger: str) -> tuple[dict, bool]:
    """(row, may_run). Creates the row, or takes a retryable one for another attempt."""
    now = utc_now()
    with rt.engine.begin() as conn:
        row = (
            conn.execute(
                select(coach_run).where(coach_run.c.job == job, coach_run.c.run_key == run_key)
            )
            .mappings()
            .first()
        )
        if row is None:
            run_id = conn.execute(
                insert(coach_run)
                .values(
                    job=job,
                    run_key=run_key,
                    for_date=for_date,
                    trigger=trigger,
                    status="running",
                    attempts=1,
                    model=model_for(runner_settings.load(rt), job),
                    started_at=now,
                    updated_at=now,
                    turns=0,
                    input_tokens=0,
                    output_tokens=0,
                    cache_write_tokens=0,
                    cache_read_tokens=0,
                    cost_usd=0.0,
                    harness=restart.stamp(None),  # its owner (#422)
                )
                .returning(coach_run.c.id)
            ).scalar_one()
            fresh = conn.execute(select(coach_run).where(coach_run.c.id == run_id)).mappings()
            return dict(fresh.one()), True
        row = dict(row)
        waited = waiting_for_model(row)  # skipped until a model was chosen: now it may run
        if row["status"] in ("done", "skipped") and not waited:
            return row, False
        harness = row["harness"] if isinstance(row["harness"], dict) else {}
        if (
            row["status"] == "running"
            and (row["entry_id"] or harness.get("wrote"))
            and not restart.alive(row)
        ):
            # A restart cut it off after it wrote (#422): what it made stands; never again.
            conn.execute(
                update(coach_run)
                .where(coach_run.c.id == row["id"])
                .values(status="done", stop_reason=restart.NOTE, finished_at=now, updated_at=now)
            )
            row.update(status="done", stop_reason=restart.NOTE)
            return row, False
        # Held by the monthly limit, waiting for a model, or stopped by a restart before it
        # wrote (#422): that attempt does not count.
        budget_retry = row["status"] == "budget" or waited or row["stop_reason"] == restart.NOTE
        if not budget_retry and row["attempts"] >= MAX_ATTEMPTS:
            if row["status"] != "failed":  # a crash on the last attempt
                conn.execute(
                    update(coach_run)
                    .where(coach_run.c.id == row["id"])
                    .values(
                        status="failed",
                        finished_at=now,
                        updated_at=now,
                        error=row["error"] or "stopped during its last attempt",
                    )
                )
            return row, False
        conn.execute(
            update(coach_run)
            .where(coach_run.c.id == row["id"])
            .values(
                status="running",
                attempts=row["attempts"] if budget_retry else row["attempts"] + 1,
                trigger=trigger,
                updated_at=now,
                error=None,
                stop_reason=None,
                # A new attempt: nothing of it is written yet (an earlier one's write or
                # entry must not make a restart of this one count as done).
                entry_id=None,
                harness=restart.stamp({k: v for k, v in harness.items() if k != "wrote"}),
                # A run that waited for a model runs on the one chosen since.
                **({"model": model_for(runner_settings.load(rt), job)} if waited else {}),
            )
        )
        row.update(status="running")
        return row, True


def _save(rt, run_id: int, **values: Any) -> None:
    values.setdefault("updated_at", utc_now())
    if "harness" in values:
        values["harness"] = restart.stamp(values["harness"])
    with rt.engine.begin() as conn:
        conn.execute(update(coach_run).where(coach_run.c.id == run_id).values(**values))


def _audit(rt, run: dict[str, Any], result: RunResult) -> None:
    try:
        with rt.engine.begin() as conn:
            conn.execute(
                audit_log.insert().values(
                    at=utc_now(),
                    actor=ACTOR,
                    action="coach_runner.run",
                    detail={
                        "job": run["job"],
                        "run_key": run["run_key"],
                        "trigger": run["trigger"],
                        "model": run.get("model") or "",
                        "status": result.status,
                        "turns": result.turns,
                        "stop": result.stop,
                        "cost_usd": round(result.cost_usd, 4),
                        "entry_id": result.entry_id,
                        "mailed": result.mailed,
                    },
                    client_id="coach-runner",
                    author=RUNNER_AUTHOR,
                    target=f"coach_run:{run['id']}",
                    outcome=(f"{result.status}: {result.error}" if result.error else result.status)[
                        :300
                    ],
                )
            )
    except Exception:
        log.exception("could not write the coach runner audit row")


# --- prompt and context ----------------------------------------------------------------------


def system_blocks(
    rt, job: str, prefix: caching.Prefix, ttl: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """The stable part (#260): the family's shared prefix (the MCP guide and the athlete's
    stable context, after the tool definitions; one breakpoint at its end), then the task's
    prompt with its harness rules (a second breakpoint). ``ttl`` None: no cache markers
    (a provider without explicit prompt caching)."""
    job_block: dict[str, Any] = {
        "type": "text",
        "text": prompts.job_prompt(rt.settings, job, rt.engine),
    }
    if ttl:
        job_block["cache_control"] = caching.control(ttl["job"])
    return [*prefix.system(ttl["prefix"] if ttl else None), job_block]


def _reply_lines(replies: list[dict[str, Any]], name: str = prompts.DEFAULT_NAME) -> str:
    if not replies:
        return f"Antwoorden van {name} sinds de vorige run: geen."
    lines = [f"Antwoorden van {name} sinds de vorige run (oudste eerst):"]
    for reply in replies:
        when = reply["at"][:16].replace("T", " ")
        about = reply["entry_first_line"].replace('"', "'")
        lines.append(
            f'- antwoord #{reply["id"]} (approval_id "reply:{reply["id"]}" als het een '
            f"akkoord is) op entry #{reply['entry_id']} ({reply['entry_type']}, "
            f"{reply['for_date']}, "
            f'"{about}") om {when} UTC:\n  """{reply["text"]}"""'
        )
    return "\n".join(lines)


def entry_key(job: str, for_date: date, run_key: str | None = None) -> str:
    """The entry's idempotency key. A scheduled run keys on the day; a test or a redo
    (Coach → Settings) gets its own, else it would get the day's earlier entry back."""
    key = f"{job}-{for_date.isoformat()}"
    if run_key and run_key != for_date.isoformat():
        key += f"-{run_key}"
    return key


def insight_key(activity_id: str, run_key: str | None = None, *, redo: bool = False) -> str:
    """The insight entry's idempotency key: ``insight-<id>``, and for a redo (#158) with
    the redo's run key, so the new entry does not get the earlier one back."""
    key = f"insight-{activity_id}"
    return f"{key}-{run_key}" if redo and run_key else key


def _insight_lines(payload: dict[str, Any], run_key: str | None) -> str:
    """The keys the insight writes with, and for a redo that it replaces an existing one."""
    ids = [str(i) for i in payload.get("activity_ids") or []]
    if not ids:
        return ""
    redo = bool(payload.get("redo"))
    keys = ", ".join(
        f'activity_id "{i}": idempotency_key "{insight_key(i, run_key, redo=redo)}"' for i in ids
    )
    lines = [f"Schrijf per activiteit met deze idempotency_key: {keys}."]
    if redo:
        replaces = payload.get("replaces")
        which = f" (entry #{replaces})" if replaces else ""
        lines.append(
            f"Dit is een redo: deze activiteit heeft al een inzicht{which}, en de atleet vraagt "
            "een nieuw inzicht. Sla haar dus niet over omdat er al een is (ook al staat ze in "
            "vibesynergy_activity_insights als present): schrijf een vervangend inzicht met de "
            "idempotency_key hierboven. Het nieuwste inzicht telt; het vorige blijft in het "
            "log staan."
        )
    return "\n" + "\n".join(lines)


def start_message(
    rt,
    job: str,
    for_date: date,
    *,
    replies: list[dict[str, Any]] | None = None,
    payload: dict[str, Any] | None = None,
    run_key: str | None = None,
    harness: dict[str, Any] | None = None,
) -> str:
    """The first user turn. ``harness``, when given, receives the preloaded block report."""
    if job not in registry.BY_ID:
        raise RunnerError(f"{job} is not a harness task", retry=False)
    iso_year, iso_week, _ = for_date.isocalendar()
    head = (
        f"Run: {job}. Datum: {format_user_date(for_date)} ({for_date.isoformat()}), "
        f"tijdzone {zone(rt).key}, ISO-week {iso_year}-W{iso_week:02d}."
    )
    if job == "insight":
        p = payload or {}
        ids = ",".join(p.get("activity_ids") or [])
        fire = f"event={p.get('event_type', 'activity.published')} event_id={p.get('event_id', '')}"
        from vibesynergy.query import publication_auto

        return (
            f"{head}\n<routine-fire-payload>{fire} activity_ids={ids}</routine-fire-payload>"
            + f"\nTaal van het publieke inzicht en de naam: {publication_auto.language(rt)}."
            + _insight_lines(p, run_key)
            + _preloaded(rt, job, for_date, harness, activity_ids=p.get("activity_ids") or [])
        )
    if job == "replan":
        from vibesynergy.coach_runner import replan

        p = payload or {}
        prepared = p.get("prepared") or {}
        return f"{head}\n{replan.start_lines(prepared)}" + _preloaded(
            rt, job, for_date, harness, replan=prepared
        )
    key = entry_key(job, for_date, run_key)
    entry = ENTRY_TYPES[job]
    replied = _reply_lines(replies or [], prompts.athlete_name(rt.settings))
    return (
        f'{head}\nSchrijf je entry met entry_type "{entry}", idempotency_key "{key}" en '
        f'for_date "{for_date.isoformat()}".'
        + _advice_lines(rt, job, for_date, payload, key)
        + f"\n\n{replied}"
        + _about(payload)
        + _preloaded(
            rt, job, for_date, harness, activity_ids=(payload or {}).get("activity_ids") or []
        )
    )


CHANGE_NAMES = {
    "sleep": "slaap",
    "hrv": "HRV",
    "checkin": "de check-in",
    "note": "een notitie",
    "injury": "pijn of een blessure",
    "activity": "een training (gedaan of gewijzigd)",
    "plan": "het plan",
    "revision": "een herziening van het schema (Schema herzien)",
    "reply": "een antwoord van {name}",
}


def _advice_lines(
    rt, job: str, for_date: date, payload: dict[str, Any] | None, key: str | None = None
) -> str:
    """For a daily advice: the day it is for, and for a new version what came in (#90)."""
    target = _advice_target(job, for_date)
    if target is None:
        return ""
    lines = [
        f"Dit advies (kleur, safety, sessies) geldt voor {format_user_date(target)} "
        f"({target.isoformat()})."
    ]
    changes = (payload or {}).get("changes") or []
    if changes:
        name = prompts.athlete_name(rt.settings)
        what = ", ".join(CHANGE_NAMES.get(c, c).format(name=name) for c in changes)
        lines.append(
            f"Dit is een nieuwe versie van het huidige advies: sinds de vorige versie kwam "
            f"nieuw binnen: {what}. Lees dat eerst. Schrijf het hele advies opnieuw; het "
            "vervangt de vorige versie. Verandert er niets aan kleur, veiligheid of "
            "sessies, zeg dat dan kort."
        )
    previous = _previous(rt, target, key)
    if previous is not None:
        # The day thread (#115): the version this one replaces, named, so the model does
        # not have to find it.
        when = str(previous.get("at") or "")[11:16]
        lines.append(
            f"De huidige versie voor die dag is advies #{previous['id']} (versie "
            f'{previous.get("version")}, {when} UTC): "{previous["advice"][:200]}". Jouw '
            "entry is de volgende versie: bouw erop voort (blok day_thread) en geef "
            f'changed_because = {{"previous": {previous["id"]}, "reason": "wat verandert '
            'tegenover die versie en waarom"}.'
        )
    return "\n" + "\n".join(lines)


def _previous(rt, target: date, key: str | None = None) -> dict[str, Any] | None:
    """The day's current advice version, which this run's advice replaces (#115). ``key``
    is the run's own entry key: an entry an earlier attempt of this run wrote is not it."""
    from vibesynergy.query import daily_advice

    try:
        return daily_advice.previous_version(rt, target, key=key, author=RUNNER_AUTHOR)
    except Exception:
        log.exception("coach runner: reading the day thread failed")
        return None


def _about(payload: dict[str, Any] | None) -> str:
    """What an event task is about (a test session and its activities), for the model."""
    p = payload or {}
    if not p.get("session_id"):
        return ""
    ids = ", ".join(p.get("activity_ids") or [])
    return f"\n\nGeplande sessie: {p['session_id']}. Activiteiten van die dag: {ids}."


def _preloaded(
    rt, job: str, for_date: date, harness: dict[str, Any] | None = None, **extra: Any
) -> str:
    """The task's context chain, loaded before the first turn so the model starts
    with what it always needs. Tools stay available for anything beyond it."""
    found = context.preload(rt, job, for_date, skip=context.PREFIX_BLOCKS, **extra)
    if harness is not None:
        harness.update(context=found["version"], blocks=found["blocks"])
    return "\n\nVooraf geladen context (stand van nu; haal meer op met de tools):\n" + found["text"]


def contract_issues(
    job: str,
    entry: dict[str, Any] | None,
    for_date: date | None = None,
    previous: int | None = None,
) -> list[str]:
    """Where the entry a run wrote misses the task's output contract. Any issue fails the
    run (fail closed, #88): the entry is marked invalid and is not mailed.

    The write itself was already checked (``contract.check_write`` refuses a bad entry back
    to the model, which can then repair it). This is the second net, for what only the run
    knows: the entry is of the task's type, for the run's day, within the task's length,
    written under this harness, and a daily advice carries its safety outcome and, when
    the day already had a version at the start of the run (``previous``), builds on the
    day thread (``changed_because``, #115)."""
    task = registry.BY_ID.get(job)
    if task is None or entry is None:
        return []
    issues = []
    want = task.contract.entry_type
    if want and entry.get("entry_type") != want:
        issues.append(f"entry_type {entry.get('entry_type')} instead of {want}")
    text = str(entry.get("text") or "")
    if "summary" in task.contract.required and not text.strip():
        issues.append("no summary")
    limit = task.contract.max_words
    words = len(text.split())
    if limit and words > limit * contract.WORD_SLACK:
        issues.append(f"{words} words, contract is {limit}")
    written_for = entry.get("for_date")
    if "for_date" in task.contract.required and written_for is None:
        issues.append("no for_date")
    elif for_date is not None and written_for is not None and written_for != for_date:
        issues.append(f"for_date {written_for} instead of {for_date}")
    meta = entry.get("meta") or {}
    stamp = meta.get("harness") or {}
    if stamp.get("via") != "runner" or stamp.get("task") != job:
        issues.append("not written under this run's harness")
    if task.contract.safety:
        safety = meta.get("safety")
        if not isinstance(safety, dict) or safety.get("level") not in contract.LEVELS:
            issues.append("no safety outcome (level, colour, reasons)")
        if previous is not None and not (meta.get("changed_because") or {}).get("reason"):
            issues.append(f"ignores the day thread: no changed_because for advice #{previous}")
    return issues


def _mark_invalid(rt, entry_id: int, issues: list[str]) -> None:
    """An entry that failed the contract stays in the log, marked: nothing downstream
    (the mail, the dashboard, #89's current advice) may treat it as valid."""
    with rt.engine.begin() as conn:
        meta = conn.execute(
            select(coach_decision_log.c.meta).where(coach_decision_log.c.id == entry_id)
        ).scalar()
        merged = dict(meta or {})
        merged["harness"] = {**(merged.get("harness") or {}), "valid": False, "issues": issues}
        conn.execute(
            update(coach_decision_log)
            .where(coach_decision_log.c.id == entry_id)
            .values(meta=merged)
        )


def find_entry(
    rt, job: str, for_date: date, since: datetime, run_key: str | None = None
) -> dict[str, Any] | None:
    """The entry this run wrote: by its idempotency key, else the runner's newest entry of
    that type since the run started."""
    key = entry_key(job, for_date, run_key)
    with rt.engine.connect() as conn:
        row = (
            conn.execute(
                # Its own entry only: a key belongs to its author (#118), and a key
                # another AI coach used first is stored for the runner with its suffix.
                select(coach_decision_log).where(
                    coach_decision_log.c.idempotency_key.in_((key, f"{key}-coach-runner")),
                    coach_decision_log.c.author == RUNNER_AUTHOR,
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            row = (
                conn.execute(
                    select(coach_decision_log)
                    .where(
                        coach_decision_log.c.author == RUNNER_AUTHOR,
                        coach_decision_log.c.entry_type == ENTRY_TYPES[job],
                        coach_decision_log.c.at >= since,
                    )
                    .order_by(coach_decision_log.c.id.desc())
                )
                .mappings()
                .first()
            )
    return dict(row) if row else None


# --- the run -------------------------------------------------------------------------------


def _client(rt, client: ModelClient | None, provider: str = "anthropic") -> ModelClient:
    """The model client for a task: its provider's, with the fallback model behind it when one
    is chosen (#1062)."""
    if client is not None:
        return _provider_client(rt, client, provider)
    cfg = runner_settings.load(rt)
    if not cfg.falls_back:
        return _provider_client(rt, None, provider)
    first, failed = None, None
    try:
        first = _provider_client(rt, None, provider)
    except RunnerError as exc:
        failed = ModelError(str(exc), retry=exc.retry)
    return FallbackClient(
        rt, cfg, provider, first, lambda other: _provider_client(rt, None, other), failed
    )


def _provider_client(rt, client: ModelClient | None, provider: str) -> ModelClient:
    """The client of one provider, with its prompt-cache fields (#260). Only for a runtime
    that hides what an AI may not read (``ai_view``)."""
    if not ai_view.is_ai(rt):
        raise RuntimeError("a model runs on ai_view.runtime(rt), not on the full runtime")
    if client is not None:
        return client
    from vibesynergy.coach_runner import catalog, signin

    if signin.gives_key(rt, provider):
        # OpenRouter: the key its sign-in handed out wins over a typed one; both pay per token.
        key = signin.api_key(rt, provider) or runner_settings.api_key(rt, provider)
        if not key:
            raise RunnerError(f"no {provider} API key", retry=False)
        return OpenAICompatClient(
            runner_settings.PROVIDER_URLS[provider],
            key,
            provider=provider,
            prices=catalog.prices(rt, provider),
        )
    linked = signed_in_client(rt, provider)
    if linked is not None:
        return linked
    key = runner_settings.api_key(rt, provider)
    if provider == "anthropic":
        if not key:
            raise RunnerError(f"no {provider} API key", retry=False)
        return AnthropicClient(key)
    if provider in runner_settings.ADDRESSES:
        cfg = runner_settings.load(rt)
        address = cfg.address(provider)
        if not address:
            of = "local server" if provider == "local" else "OpenAI-compatible API"
            raise RunnerError(f"no address for the {of}", retry=False)
        return OpenAICompatClient(
            address,
            key,
            provider=provider,
            local_hints=provider == "local" and bool((cfg.caching or {}).get("local_hints")),
        )
    if not key:
        raise RunnerError(f"no {provider} API key", retry=False)
    url = runner_settings.PROVIDER_URLS[provider]
    if provider == "openai":
        return OpenAIClient(url, key, cache_key=caching.CACHE_KEY)
    return OpenAICompatClient(url, key, provider=provider, cache_key=caching.CACHE_KEY)


def signed_in_client(rt, provider: str) -> ModelClient | None:
    """The client for a provider the athlete signed in to (#399), which wins over its API
    key; None when there is no such link."""
    from vibesynergy.coach_runner import signin

    if not signin.linked(rt, provider):
        return None
    cfg = signin.config(rt, provider)
    token = signin.token_source(rt, provider)
    try:
        if cfg["api"] == "responses":
            device = cfg["flow"] == "device"  # the ChatGPT backend: its headers, plain tools
            return ResponsesClient(
                cfg["base_url"],
                token,
                headers=signin.request_headers(rt, provider),
                namespace=not device,
            )
        return AnthropicClient(token=token, base_url=cfg.get("base_url") or None)
    except ValueError as exc:  # no token: signed out, or the provider was not reachable
        failure = token_failure(exc)
        raise RunnerError(str(failure), retry=failure.retry) from exc


def run_cost(provider: str, model: Any, counts: dict[str, int], model_name: str | None) -> float:
    """What a call cost in dollars: nothing on a local server, and nothing extra on a
    signed-in account, whose use is part of the athlete's plan (#399). The cost a provider
    reports with the answer (OpenRouter) counts as it is; otherwise the model's price, from
    the provider's list where it has one (``prices`` on the client), else ``pricing``. Another
    OpenAI-compatible API counts only what it reports: behind it may be a paid service, a plan
    or a machine of the athlete's own, and its model names tell nothing about the price."""
    if isinstance(model, FallbackClient):
        return model.call_cost(counts, model_name)
    if provider == "local" or getattr(model, "billing", None) == PLAN:
        return 0.0
    if provider == "compatible" and "reported_micro_usd" not in counts:
        return 0.0
    listed = getattr(model, "prices", None) or {}
    return pricing.cost_usd(counts, model_name, listed.get(model_name or ""))


@ai_view.only
def run(
    rt,
    job: str,
    run_key: str,
    for_date: date,
    *,
    trigger: str = "schedule",
    payload: dict[str, Any] | None = None,
    client: ModelClient | None = None,
) -> RunResult:
    cfg = runner_settings.load(rt)
    if not cfg.enabled or not cfg.api_key_set:
        return RunResult(status="off")
    if trigger not in handler.MANUAL_TRIGGERS and not handler.builtin_runs(cfg, job):
        # The athlete's own AI agent handles this task (#643): no API run, no cost. The
        # trigger is in the inbox (``coach.due``); the agent writes the entry.
        return RunResult(status="skipped")
    if job == "reply":
        # The answer to a reply (#606): one call without tools on its own small path.
        from vibesynergy.coach_runner import reply_answer

        return reply_answer.run(rt, cfg, run_key, for_date, trigger=trigger, client=client)
    if job == "plan_review":
        from vibesynergy.coach_runner import plan_review

        return plan_review.run(rt, cfg, run_key, for_date, trigger=trigger, client=client)
    if job == "plan_panel":
        from vibesynergy.coach_runner import plan_panel

        return plan_panel.run(rt, cfg, run_key, for_date, trigger=trigger, client=client)
    if job not in registry.live():
        # No model call outside the registry (#88): a job without a task has no prompt
        # version, no context chain and no contract, so it does not run.
        log.warning("coach runner: %s is not a live harness task; not run", job)
        return RunResult(status="failed", error=f"{job} is not a harness task")
    if job == CHAT_TASK:
        # A chat turn is not a queued run: it has its own lane (coach_runner.chat, #382).
        return RunResult(status="failed", error="the chat runs through coach_runner.chat")
    if over_budget(rt, cfg):
        check_budget(rt, cfg)
        existing = get_run(rt, job, run_key)
        if existing is None:
            row, _ = _claim(rt, job, run_key, for_date, trigger)
            _save(rt, row["id"], status="budget", stop_reason="monthly_cap")
            result = RunResult(status="budget", run_id=row["id"], stop="monthly_cap")
            _audit(rt, {**row, "trigger": trigger}, result)
            return result
        if existing["status"] in ("running", "failed") and existing["attempts"] < MAX_ATTEMPTS:
            _save(rt, existing["id"], status="budget", stop_reason="monthly_cap")
            return RunResult(status="budget", run_id=existing["id"], stop="monthly_cap")
        return RunResult(status=existing["status"], run_id=existing["id"])
    if job in cfg.tasks and not runner_settings.chosen(runner_settings.choice(cfg, job)):
        return _no_model(rt, job, run_key, for_date, trigger)
    row, may_run = _claim(rt, job, run_key, for_date, trigger)
    if not may_run:
        return RunResult(status="skipped", run_id=row["id"], entry_id=row.get("entry_id"))
    started = utc_now()
    log.info("coach runner: %s %s started (attempt %d)", job, run_key, row["attempts"])
    # A replan run (#229 phase 4): one mirror of its revision once the run's status is
    # saved, however it ended; the mirror waits while the run writes.
    try:
        try:
            with restart.running(row["id"]):
                result = _loop(rt, cfg, row, job, for_date, payload, client, started)
        except RunnerError as exc:
            _save(rt, row["id"], status="failed", error=str(exc)[:500], finished_at=utc_now())
            failed = get_run(rt, job, run_key) or row
            result = RunResult(
                status="failed",
                run_id=row["id"],
                cost_usd=failed["cost_usd"],
                turns=failed["turns"],
                error=str(exc),
            )
            _audit(rt, row, result)
            log.warning("coach runner: %s %s failed: %s", job, run_key, exc)
            check_budget(rt, cfg)
            if exc.retry and (row["attempts"] < MAX_ATTEMPTS or restart.draining()):
                raise
            notify_failure(rt, job, for_date, result.error or "")
            return result
        except Exception as exc:
            # Anything unexpected (a malformed answer from a local model server, a locked
            # database): the run must not stay "running", or today's run is never tried again
            # and nobody hears about it. The job queue retries; the last attempt tells the athlete.
            message = f"{type(exc).__name__}: {exc}"[:500]
            with contextlib.suppress(Exception):
                _save(rt, row["id"], status="failed", error=message, finished_at=utc_now())
            log.exception("coach runner: %s %s failed unexpectedly", job, run_key)
            if row["attempts"] >= MAX_ATTEMPTS:
                with contextlib.suppress(Exception):
                    notify_failure(rt, job, for_date, message)
            raise
    finally:
        if job == "replan":
            from vibesynergy.coach_runner import replan

            replan.after_run(rt)
    _audit(rt, row, result)
    if result.status == "failed":
        notify_failure(rt, job, for_date, result.error or "")
    log.info(
        "coach runner: %s %s %s after %d turns, $%.4f",
        job,
        run_key,
        result.status,
        result.turns,
        result.cost_usd,
    )
    check_budget(rt, cfg)
    return result


def waiting_for_model(row: dict[str, Any] | None) -> bool:
    """A run skipped because its task had no model (``_no_model``): it runs once one is
    chosen, still inside its window (``schedule.due_runs``)."""
    return bool(row) and row["status"] == "skipped" and row.get("stop_reason") == "no_model"


def may_retry(rt, row: dict[str, Any] | None) -> bool:
    """Whether a run already kept for today may run again: one stopped by the monthly limit
    (the limit was raised), or one that waited for a model that is now chosen."""
    if row is None:
        return False
    if row["status"] == "budget":
        return True
    if not waiting_for_model(row):
        return False
    cfg = runner_settings.load(rt)
    return runner_settings.chosen(runner_settings.choice(cfg, row["job"]))


def _no_model(rt, job: str, run_key: str, for_date: date, trigger: str) -> RunResult:
    """No model is chosen for the task yet (a new install): the run is kept as skipped with
    one plain line, so it is not tried again every tick and the settings page says why. Once
    a model is chosen it runs after all (``may_retry``)."""
    existing = get_run(rt, job, run_key)
    if existing is not None and waiting_for_model(existing):
        return RunResult(status="skipped", run_id=existing["id"], error=runner_settings.NO_MODEL)
    row, may_run = _claim(rt, job, run_key, for_date, trigger)
    if may_run:
        _save(
            rt,
            row["id"],
            status="skipped",
            stop_reason="no_model",
            error=runner_settings.NO_MODEL,
            finished_at=utc_now(),
        )
        log.warning("coach runner: %s %s skipped: no model is chosen", job, run_key)
    return RunResult(status="skipped", run_id=row["id"], error=runner_settings.NO_MODEL)


FAILED_SUBJECT = "Coach report failed: {job}, {day}"
FAILED_TEXT = (
    "Your AI coach could not finish the {job} report for {day}, so no report came. "
    "Try again with Test now under Coach → Settings."
)
JOB_NAMES = {
    "morning": "Morning advice",
    "evening": "Evening review",
    "weekly": "Week review",
    "monthly": "Month report",
    "block": "Block review",
    "race": "Race brief",
    "test": "Test evaluation",
    "thresholds": "Threshold check",
    "kb": "Knowledge base care",
    "injury": "Injury check",
    "checkin": "Check-in reaction",
}


def notify_failure(rt, job: str, for_date: date, error: str) -> list[str]:
    """when something goes wrong I must get a message. A report run that
    ends without a report sends one, on mail and push, with what went wrong in short."""
    if job not in JOB_NAMES:
        return []  # the insight line has no report to miss
    from vibesynergy.core.user_datetime import format_user_short_day

    lang = report.language(rt.settings, rt.engine)
    tr = i18n.translator(lang)
    day = format_user_short_day(for_date, lang)
    name = tr(JOB_NAMES[job])
    text = tr(FAILED_TEXT, job=name.lower(), day=day)
    if error:
        text += "\n\n" + tr("What went wrong: {error}", error=error[:300])
    link = alerts.portal_url(rt, "#/coach/settings")
    try:
        if not contact.allowed(rt):
            # Outside the contact window (#119) the notice waits until it opens.
            contact.hold_message(
                rt,
                key=f"failed:{job}:{for_date.isoformat()}",
                subject=tr(FAILED_SUBJECT, job=name, day=day),
                body=f"{text}\n\n{link}".strip(),
                only=["email", "push"],
                url="/#/coach/settings",
            )
            return []
        return alerts.deliver(
            rt,
            tr(FAILED_SUBJECT, job=name, day=day),
            f"{text}\n\n{link}".strip(),
            only=["email", "push"],
            url="/#/coach/settings",
        )
    except Exception:  # never let the warning hide the failure itself
        log.exception("coach runner: warning about the failed %s run failed", job)
        return []


def _replan_prepare(rt, row, for_date, payload) -> dict[str, Any]:
    """The replan task's code part before the model (#229 phase 3): the cause, and the
    builder's revision from the first affected week. Kept in the run's harness, so a retry
    does not build again."""
    from vibesynergy.coach_runner import replan

    # Today as it is now, not the day it was queued: past days are never changed.
    today = max(for_date, utc_now().astimezone(zone(rt)).date())
    prepared = replan.prepare(rt, row, payload, today)
    _save(rt, row["id"], harness={**(row.get("harness") or {}), "replan": prepared})
    row["harness"] = {**(row.get("harness") or {}), "replan": prepared}
    return prepared


def _loop(rt, cfg, row, job, for_date, payload, client, started) -> RunResult:
    prepared: dict[str, Any] | None = None
    fam = caching.family(job)
    if job == "replan":
        from vibesynergy.coach_runner import replan

        prepared = _replan_prepare(rt, row, for_date, payload)
        if replan.cancelled(rt, row["run_key"]):
            # A newer change interrupted it (#267): the builder's revision stands.
            return _interrupted(rt, row, prepared, None, 0, 0.0)
        if replan.nothing_to_do(prepared):
            # The builder changed nothing and no comment waits: no model call.
            _save(rt, row["id"], status="done", finished_at=utc_now(), stop_reason="no_change")
            return RunResult(status="done", run_id=row["id"], stop="no_change")
        if replan.notes_only(prepared):
            fam = task_tools.REPLAN_NOTES  # few tools: it only rewrites week notes (#1002)
        payload = {**(payload or {}), "prepared": prepared}
    provider = provider_for(cfg, job)
    model = _client(rt, client, provider)
    model_name = row.get("model") or model_for(cfg, job)
    if not registry.model_ok(job, model_capabilities(provider, model_name)):
        raise RunnerError(f"{model_name} lacks what {job} needs", retry=False)
    # What this run is told and given, as one stamp; every entry it writes carries it.
    stamp = prompts.harness_stamp(rt.settings, job, rt.engine)
    under: dict[str, Any] = {
        "task": job,
        "for_date": for_date,
        "stamp": stamp,
        "run_id": row.get("id"),  # one approval, one run's change (#304)
    }
    advice_target = _advice_target(job, for_date)
    if advice_target is not None:
        # A daily advice (#90): the day it is for, and why this version is made.
        under.update(
            target=advice_target,
            trigger=row.get("trigger"),
            changes=list((payload or {}).get("changes") or []),
        )
    if job == "insight":
        ids = (payload or {}).get("activity_ids") or []
        box = ToolBox(
            rt,
            INSIGHT_SCOPES,
            only=INSIGHT_TOOLS,
            offer=caching.offer_scopes("insight"),
            # A redo (#158) writes with its own key: the run's key would otherwise
            # return the earlier insight unchanged.
            guard=insight_guard(
                rt.engine,
                ids,
                keys=[insight_key(i, row["run_key"], redo=True) for i in ids]
                if (payload or {}).get("redo")
                else None,
            ),
            run=under,
            meta_once=True,
        )
        replies: list[dict[str, Any]] = []
    elif job == "replan":
        # The revision is this run's output (#229 phase 3): the AI coach changes it only
        # with vibesynergy_revision_tune, which reads the run (revision, cause) from here.
        prepared = prepared or {}
        under.update(
            revision=prepared.get("revision"),
            cause=prepared.get("cause"),
            horizon_end=prepared.get("horizon_end"),
            propose=bool(prepared.get("propose")),
            texts=bool(prepared.get("texts")),
            run_id=row["id"],
        )
        box = ToolBox(
            rt,
            COACH_SCOPES | set(registry.BY_ID[job].scopes),
            guard=replan_guard(),
            run=under,
            meta_once=True,
            offer=caching.offer_scopes("coach"),
            only=task_tools.only(fam),
        )
        replies = []
    else:
        box = ToolBox(
            rt,
            COACH_SCOPES | set(registry.BY_ID[job].scopes),
            guard=kb_guard() if job == "kb" else None,
            run=under,
            meta_once=True,
            offer=caching.offer_scopes("coach"),
            only=task_tools.only(caching.family(job), starts=full_ai.held_by_runner(cfg.full_ai)),
        )
        replies = coach_replies.unread(rt.engine)
    # The comments on KB changes the run is shown (#236): read once the run went well.
    kb_comment_ids: list[int] = []
    if "kb_comments" in registry.chain_for(job):
        from vibesynergy.query import change_entry

        kb_comment_ids = [
            int(c["id"])
            for c in change_entry.open_comments(
                rt.engine, subject=change_entry.KB_CHANGE, exclude_author=RUNNER_AUTHOR
            )
        ]
    tools = box.definitions()
    # The shared cached prefix (#260): tools, guide and stable context, byte-identical
    # across the family's tasks and runs; the TTLs from the settings or the measured spacing.
    prefix = caching.build_prefix(rt, fam, tools, utc_now().astimezone(zone(rt)).date())
    cached = "prompt_cache" in model_capabilities(provider, model_name)
    ttl = caching.choose_ttl(rt, cfg, job, model_name) if cached else None
    try:
        system = system_blocks(rt, job, prefix, ttl)
    except prompts.PromptError as exc:
        raise RunnerError(str(exc), retry=False) from exc
    # The task's reasoning level (#291), fitted to what the model takes (#295); in the run
    # log for the cost report. It is not part of the shared cached prefix (#260).
    from vibesynergy.coach_runner import catalog

    spec = catalog.reasoning(rt, provider, model_name)
    reasoning = catalog.resolve(spec, runner_settings.reasoning_choice(cfg, job))
    options = request_options(provider, model_name, reasoning, spec)
    harness: dict[str, Any] = {
        "version": contract.HARNESS_VERSION,
        "reasoning": reasoning,
        "stamp": stamp,
        "rules": prompts.RULES_VERSION,
        "prompt": prompts.prompt_version(rt.settings, job, rt.engine),
        "cache": {
            "family": fam,
            "provider": provider,
            "model": model_name,
            "fingerprint": prefix.fingerprint,
            "parts": prefix.parts,
            "job_block": caching.digest(system[-1]["text"]),
            "ttl": ttl,
            "prefix_tokens": prefix.tokens_estimate,
        },
    }
    if prepared is not None:
        harness["replan"] = prepared
    if advice_target is not None:
        # The inputs this version starts from: new data after this is a change (#90).
        from vibesynergy.coach_runner import triggers

        harness["target"] = advice_target.isoformat()
        harness["changes"] = under["changes"]
        before = _previous(rt, advice_target, entry_key(job, for_date, row["run_key"]))
        harness["previous"] = before["id"] if before else None
        try:
            harness["inputs"] = triggers.fingerprint(rt, advice_target)
        except Exception:
            log.exception("coach runner: reading the advice inputs failed")
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": start_message(
                rt,
                job,
                for_date,
                replies=replies,
                payload=payload,
                run_key=row["run_key"],
                harness=harness,
            ),
        }
    ]
    # The stable blocks are in the prefix now; a block that failed there is reported too.
    harness["blocks"] = prefix.context_blocks + list(harness.get("blocks") or [])
    _save(rt, row["id"], harness=harness)
    totals = {k: row[f"{k}_tokens"] for k in pricing.COUNTERS}
    cost = float(row["cost_usd"])
    turns = int(row["turns"])
    stop: str | None = None
    guard = guards.LoopGuard(box.is_write)
    continued = 0  # continuations of the answer being written
    ended_cut = False  # the run ended on a response cut at the model's limit
    last_read = 0  # what the last call read: the context window's use

    def stopped() -> bool:
        """A newer change interrupted this replan run (#267): asked before every model
        turn and every tool call, so a write is never cut off halfway."""
        if job != "replan":
            return False
        from vibesynergy.coach_runner import replan

        return replan.cancelled(rt, row["run_key"])

    def count(found: Any) -> dict[str, int]:
        nonlocal cost
        counts = pricing.tokens(found)
        if (over := fallback.fell(model)) and "segments" not in harness:
            # The provider failed (#1062): each model's share counts under its own name.
            before_turns = turns
            if lost := cast(FallbackClient, model).take_lost():
                before_turns += 1
                for key in pricing.COUNTERS:
                    totals[key] += lost["counts"][key]
                cost += lost["cost"]
            before = pricing.columns(totals)
            first = {**over["from"], "reasoning": reasoning}
            harness["segments"] = [
                fallback.segment(
                    first, {**before, "turns": before_turns, "cost_usd": round(cost, 6)}
                ),
                fallback.segment(over["to"], {}),
            ]
            fallback.note(harness, model)
            # The run log names the model that answered, and the prefix is warm there.
            harness["cache"].update(provider=over["to"]["provider"], model=over["to"]["model"])
            _save(rt, row["id"], model=over["to"]["model"])
        spent = run_cost(provider, model, counts, model_name)
        for key in pricing.COUNTERS:
            totals[key] += counts[key]
        cost += spent
        if over:
            share = harness["segments"][-1]
            share["turns"] += 1
            for key in pricing.COUNTERS:
                share[f"{key}_tokens"] += counts[key]
            share["cost_usd"] = round(share["cost_usd"] + spent, 6)
        return counts

    def saved(stop_reason: str | None) -> None:
        _save(
            rt,
            row["id"],
            turns=turns,
            input_tokens=totals["input"],
            output_tokens=totals["output"],
            cache_write_tokens=totals["cache_write"],
            cache_read_tokens=totals["cache_read"],
            cost_usd=round(cost, 6),
            stop_reason=stop_reason,
            harness=harness,
        )

    for _ in range(cfg.max_turns):  # a last-resort backstop, far beyond normal use
        if stopped():
            stop = "interrupted"
            break
        if restart.draining():
            # The service stops (#422), at a safe point: what the tools wrote stands and the
            # run records it; a run that wrote nothing yet is tried again after the restart.
            if not guard.wrote:
                saved(restart.NOTE)
                raise RunnerError("interrupted by a restart", retry=True)
            stop = restart.NOTE
            break
        if cfg.max_output_tokens is not None and totals["output"] >= cfg.max_output_tokens:
            stop = "max_output_tokens"  # only when config.toml sets a total
            break
        # Read fresh before every call: runs and chat turns in parallel spend too.
        if over_budget(rt, cfg):
            stop = "monthly_cap"
            break
        request = {
            "model": model_name,
            "system": system,
            "tools": tools,
            "messages": messages,
            # Thinking, the reasoning level and prompt caching where the provider has them.
            **options,
        }
        room = guards.context_left(rt, provider, model_name, last_read, messages)
        limit = guards.response_limit(rt, provider, model_name, context_left=room)
        if limit:
            request["max_tokens"] = limit  # the model's own limit, never a cap of ours
        guards.fit_thinking(request)
        # When the prefix was last used: its cache lifetime runs from here (keep warm).
        harness["cache"]["last_call"] = utc_now().isoformat()
        try:
            response = guards.create(model.create, request, (provider, model_name))
        except ModelError as exc:
            if exc.usage:  # what the call spent, or a high estimate when that is unknown
                count(exc.usage)
                turns += 1
                if exc.cost_unknown:
                    harness["cost_unknown"] = True
                saved("error")
            if guard.wrote:
                # Its tools already wrote: what they made stands; never run again whole.
                harness["error"] = str(exc)[:300]
                stop = "context_full" if exc.context else "error"
                break
            raise RunnerError(str(exc), retry=exc.retry and not exc.context) from exc
        counts = count(response.get("usage"))
        last_read = counts["input"] + counts["cache_write"] + counts["cache_read"]
        if "first_turn" not in harness["cache"]:
            # Read and written on the first turn: a read here is a warm prefix.
            harness["cache"]["first_turn"] = {
                "read": counts["cache_read"],
                "write": counts["cache_write"],
            }
        if getattr(model, "billing", None) == PLAN:
            harness["billing"] = PLAN  # paid by the plan: no price per run
        turns += 1
        stop = response.get("stop_reason")
        saved(stop)
        content = response.get("content") or []
        uses = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
        if stop == CONTEXT_FULL:
            ended_cut = True
            break
        if stop == "max_tokens" and uses:
            # Cut inside a tool call: its input is incomplete and is never run or sent back.
            guard.cuts += 1
            harness["cut_retries"] = harness.get("cut_retries", 0) + 1
            if guard.cuts >= guards.CUTS_LIMIT:
                harness["guard"] = "cut_tool_calls"
                ended_cut = True
                break
            messages.append(with_note(messages.pop(), NOTE_SMALLER_STEPS))
            continue
        guard.cuts = 0
        messages.append({"role": "assistant", "content": content})
        if stop == "refusal":
            raise RunnerError("the model declined this run", retry=False)
        if stop == "pause_turn":
            continue
        if stop == "max_tokens":
            # Cut inside text: it goes on in the next turn until it is whole.
            continued += 1
            harness["continuations"] = harness.get("continuations", 0) + 1
            if continued > guards.CONTINUATIONS_LIMIT:
                harness["guard"] = "continuations"
                ended_cut = True
                break
            messages.append({"role": "user", "content": [{"type": "text", "text": NOTE_GO_ON}]})
            continue
        continued = 0
        if stop != "tool_use" or not uses:
            break
        results = []
        tripped = None
        guard.start_round()
        for block in uses:
            if stopped():
                stop = "interrupted"
                break
            name, arguments = block.get("name", ""), block.get("input")
            text, is_error = box.call(name, arguments)
            tripped = guard.tool(name, arguments, text, is_error) or tripped
            if guard.wrote and not harness.get("wrote"):
                harness["wrote"] = True  # a restart after this never runs it again whole
                _save(rt, row["id"], harness=harness)
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.get("id"),
                    "content": text,
                    **({"is_error": True} if is_error else {}),
                }
            )
        if stop == "interrupted":
            break
        tripped = tripped or guard.end_round()
        if tripped:
            harness["guard"] = tripped
            stop = "loop"
            break
        messages.append({"role": "user", "content": results})
    else:
        stop = "max_turns"
    if stop == "max_turns" and messages[-1]["role"] == "user":
        last = messages[-1]["content"]
        if isinstance(last, list) and last and last[-1].get("text") in CUT_NOTES:
            ended_cut = True  # the backstop came right after a cut
    if ended_cut:
        harness["ended_cut"] = True
        _save(rt, row["id"], harness=harness)
        if not guard.wrote:
            # Nothing made yet and the answer is not whole: not complete, so retried.
            if stop == CONTEXT_FULL:  # the same again would not fit either
                raise RunnerError("the run's context window ran full", retry=False)
            raise RunnerError("the run ended on a response cut at the model's limit", retry=True)
        stop = stop if stop == CONTEXT_FULL else "cut"
    log.debug("coach runner %s tools used: %s", job, ", ".join(box.calls))
    result = RunResult(status="done", run_id=row["id"], cost_usd=cost, turns=turns, stop=stop)
    finished = utc_now()
    if job in REPORT_JOBS:
        entry = find_entry(rt, job, for_date, started, row["run_key"])
        if entry is None:
            result.status = "budget" if stop == "monthly_cap" else "failed"
            result.error = f"no coach entry written (stopped: {stop})"
            if box.crashed:
                result.error += f"; tools that crashed: {', '.join(box.crashed)}"
            _save(rt, row["id"], status=result.status, error=result.error, finished_at=finished)
            return result
        result.entry_id = entry["id"]
        issues = contract_issues(job, entry, for_date, harness.get("previous"))
        _save(rt, row["id"], harness={**harness, "contract": issues})
        if issues:
            # Fail closed: an entry outside the contract is no report. It is marked
            # invalid, not mailed, and the athlete hears that the run failed.
            for issue in issues:
                log.warning("coach runner %s output contract: %s", job, issue)
            _mark_invalid(rt, entry["id"], issues)
            result.status = "failed"
            result.error = "output contract: " + "; ".join(issues)
            _save(
                rt,
                row["id"],
                status="failed",
                error=result.error[:500],
                entry_id=entry["id"],
                finished_at=finished,
            )
            return result
        coach_replies.mark_read(rt.engine, [r["id"] for r in replies], row["id"])
        if kb_comment_ids:
            from vibesynergy.query import change_entry

            change_entry.mark_read(rt.engine, kb_comment_ids, row["id"])
        _save(rt, row["id"], status="done", entry_id=entry["id"], finished_at=finished)
        if advice_target is not None and not _real_change(rt, advice_target, entry):
            # A new version that only reports or rewords the advice: no push or mail (#90,
            # #147), but the day's notice now points at this version, never at a replaced
            # one (#115).
            _save(rt, row["id"], harness={**harness, "contract": issues, "mail": "no_change"})
            try:
                report.send(rt, job, for_date, entry, advice_day=advice_target, quiet=True)
            except Exception:
                log.exception("coach runner: pointing the notice at the new version failed")
            return result
        _mail(rt, row, job, for_date, entry, result, advice_day=advice_target)
        return result
    if job == "replan" and stop == "interrupted":
        final = {**(prepared or {}), "revision": under.get("revision")}
        _save(rt, row["id"], harness={**harness, "replan": final})
        return _interrupted(rt, row, final, harness, turns, cost)
    if job == "replan":
        from vibesynergy.coach_runner import replan

        # The tuning may have made the run's revision (an injury, a comment).
        final = {**(prepared or {}), "revision": under.get("revision")}
        replan.finish(rt, row["id"], final)
        _save(rt, row["id"], harness={**harness, "replan": final})
    _save(rt, row["id"], status="done", finished_at=finished)
    return result


def _interrupted(
    rt,
    row: dict[str, Any],
    prepared: dict[str, Any],
    harness: dict[str, Any] | None,
    turns: int,
    cost: float,
) -> RunResult:
    """A replan run that a newer change interrupted (#267) ends here: done, stop reason
    ``interrupted``. Its revision stands as far as it got, its entry says it was
    interrupted, and the comments it was shown stay open for the next run."""
    from vibesynergy.coach_runner import replan

    replan.interrupted(rt, row["id"], row["run_key"], prepared)
    values: dict[str, Any] = {"status": "done", "finished_at": utc_now()}
    values["stop_reason"] = replan.INTERRUPTED
    if harness is None:
        values["harness"] = {**(row.get("harness") or {}), "replan": prepared}
    _save(rt, row["id"], **values)
    log.info("coach runner: replan %s interrupted by a newer change", row["run_key"])
    return RunResult(
        status="done", run_id=row["id"], cost_usd=cost, turns=turns, stop=replan.INTERRUPTED
    )


def _advice_target(job: str, for_date: date) -> date | None:
    """The day a daily advice run is for (the evening run: tomorrow); None otherwise."""
    from vibesynergy.query import daily_advice

    return daily_advice.target_day(job, for_date) if job in daily_advice.ADVICE_JOBS else None


def _real_change(rt, target: date, entry: dict[str, Any]) -> bool:
    """The new version is worth a push or a mail (``advice_view.notable``, #147): the first
    advice for a day, another colour, a stricter safety level, or a session decision the
    athlete acts on. A session that is now done, or wording alone, is quiet."""
    from vibesynergy.query import daily_advice

    try:
        return daily_advice.real_change(rt, target, entry)
    except Exception:
        log.exception("coach runner: comparing the advice versions failed; mailing")
        return True


def _mail(
    rt, row, job, for_date, entry, result: RunResult, *, advice_day: date | None = None
) -> None:
    current = get_run(rt, row["job"], row["run_key"]) or {}
    if current.get("mailed_at"):
        result.mailed = True
        return
    try:
        used = report.send(rt, job, for_date, entry, advice_day=advice_day)
    except Exception as exc:  # the run itself is done; the mail can be resent by hand
        log.exception("coach runner: mailing the %s report failed", job)
        _save(rt, row["id"], mail_error=type(exc).__name__)
        return
    if used:
        result.mailed = True
        _save(rt, row["id"], mailed_at=utc_now(), mail_error=None)
    elif contact.is_held(rt, int(entry["id"])):
        # Outside the contact window (#119): it goes out when the window opens.
        _save(rt, row["id"], mail_error=contact.HELD)
    else:
        _save(rt, row["id"], mail_error="not sent: no channel set up (Settings → Alerts)")


def last_runs(rt) -> dict[str, dict[str, Any] | None]:
    """The newest run per job, for the settings page."""
    jobs = [t.id for t in registry.TASKS if t.status == "live" and t.runs in ("model", "call")]
    out: dict[str, dict[str, Any] | None] = {}
    with rt.engine.connect() as conn:
        for job in jobs:
            row = (
                conn.execute(
                    select(coach_run)
                    .where(coach_run.c.job == job)
                    .order_by(coach_run.c.started_at.desc(), coach_run.c.id.desc())
                    .limit(1)
                )
                .mappings()
                .first()
            )
            out[job] = (
                {
                    "status": row["status"],
                    "for_date": row["for_date"].isoformat(),
                    "started_at": row["started_at"].isoformat(),
                    "finished_at": row["finished_at"].isoformat() if row["finished_at"] else None,
                    "turns": row["turns"],
                    "cost_usd": round(row["cost_usd"], 4),
                    "error": row["error"],
                    "harness": row["harness"],
                    "mailed": row["mailed_at"] is not None,
                    "mail_error": row["mail_error"],
                    "entry_id": row["entry_id"],
                }
                if row
                else None
            )
    return out
