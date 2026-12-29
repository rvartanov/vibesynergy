"""What the portal shows and changes of the API coach runner (Coach → Settings).

The API key is write-only: ``overview`` says whether one is set, never what it is.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from vibesynergy.coach_runner import (
    JOBS,
    catalog,
    contact,
    handler,
    prompts,
    registry,
    runner,
    signin,
)
from vibesynergy.coach_runner import schedule as runner_schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import CACHE_CONTROL
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import coach_replies, harness_audit, plan_review
from vibesynergy.store.schema import coach_decision_log

SettingsError = runner_settings.RunnerSettingsError


def overview(rt) -> dict[str, Any]:
    from vibesynergy.coach_runner import chat

    cfg = runner_settings.load(rt)
    used = runner.usage(rt)
    cap = cfg.monthly_cap_usd
    return {
        "enabled": cfg.enabled,
        # Whether a short request to the AI coach can go out now (#463): "ok", or why not
        # ("off": none set up, "budget": the monthly limit is reached).
        "ai_state": chat.unavailable(rt) or "ok",
        "api_key_set": cfg.api_key_set,
        "monthly_cap_usd": cap,
        "monthly_cap_on": cfg.monthly_cap_on,
        "models": cfg.models,
        "tasks": cfg.tasks,
        # The groups the tasks are chosen in, in order, and the model chosen per group and role.
        "groups": [
            {"id": group, "roles": {role: list(tasks) for role, tasks in roles.items()}}
            for group, roles in runner_settings.GROUPS.items()
        ],
        "group_models": cfg.group_models,
        "fallback": cfg.fallback,
        "providers": list(runner_settings.PROVIDERS),
        "keys": cfg.keys,
        # Sign-in instead of a key (#399): linked or not, when, and whether it can start.
        "signin": signin.statuses(rt),
        "local_url": cfg.local_url,
        "compatible_url": cfg.compatible_url,
        # The provider's own model lists, cached (#295), and the reasoning each model takes:
        # from the list, else the hints (#291). Defaults per task for "Default (…)".
        "catalog": catalog.state(rt),
        "reasoning_hints": catalog.hints(),
        "reasoning_levels": list(catalog.LEVELS),
        "reasoning_defaults": {
            task: runner_settings.default_reasoning(cfg, task) for task in runner_settings.TASKS
        },
        # A model per task (#421). No model is chosen in code (the AI list): the tasks still
        # to choose, for the "choose a model" state; the page offers the suggestion of the
        # provider's list that fits the task's recommendation.
        "unchosen": [
            task
            for task in runner_settings.TASKS
            if task not in runner_settings.CODE_TASKS
            and handler.builtin_runs(cfg, task)  # the athlete's own agent needs no model (#643)
            and not runner_settings.chosen(runner_settings.choice(cfg, task))
        ],
        # Who handles each task (#643): the built-in coach, the athlete's own AI agent or both,
        # and whether the agent choices are open (an MCP connection with ``coach.write`` was
        # made) or greyed.
        "handler": handler.view(rt, cfg),
        # The recommendation per task: {task: {"kind", "reasoning"}} (never applied by itself).
        "recommended": {
            task: {"kind": kind, "reasoning": level}
            for task, (kind, level) in runner_settings.RECOMMENDED.items()
        },
        # Choices that follow another task, shown in its group (no registry task of their
        # own): the chat's own lines and the advice check, with the task each follows.
        "chat_tasks": list(runner_settings.LINE_TASKS),
        "line_tasks": dict(runner_settings.LINE_TASKS),
        "max_turns": cfg.max_turns,
        "max_output_tokens": cfg.max_output_tokens,
        "usage": {**used, "share": round(used["cost_usd"] / cap, 4) if cap else None},
        "over_budget": used["cost_usd"] >= cap,
        "schedule": cfg.schedule,
        "advice": _advice(rt, cfg),
        # Prompt caching (#260): the settings, what VibeSynergy steers per provider, and the
        # cost and cache report of the last 30 days per task.
        "caching": cfg.caching,
        "cache_control": {p: list(CACHE_CONTROL.get(p, ())) for p in runner_settings.PROVIDERS},
        "cache_report": cache_report(rt),
        # The weekly look back at the tasks (#61), or None before the first one.
        "audit": harness_audit.latest(rt),
        # When an AI coach may reach the athlete (#119), for every AI coach.
        "contact": contact.state(rt),
        "timezone": runner.zone(rt).key,
        "jobs": list(JOBS),
        "last_runs": runner.last_runs(rt),
        # What the plan review found and still holds (#61), for its task card: the AI coach
        # handles it, the athlete gets no notice.
        "plan_review": plan_review.shown(rt.engine),
        "rules": {job: prompts.rules_for(job, prompts.athlete_name(rt.settings)) for job in JOBS},
        "athlete_name": prompts.athlete_name(rt.settings),
        # The harness task list: what each task loads first and how it starts.
        "registry": [
            {
                "id": task.id,
                "status": task.status,
                "runs": task.runs,
                "triggers": [trigger.kind for trigger in task.triggers],
                "context": list(registry.chain_for(task.id)),
                "approval": task.approval,
            }
            for task in registry.TASKS
        ],
    }


REPORT_DAYS = 30


def cache_report(rt, days: int = REPORT_DAYS) -> dict[str, Any]:
    """The cost and cache report per task (#260): runs, tokens, cost, hit rate, keep warm."""
    from vibesynergy.coach_runner import caching

    now = utc_now()
    return {"days": days, **caching.report(rt, now - timedelta(days=days), now)}


def _advice(rt, cfg) -> dict[str, Any]:
    """The advice during the day (#90): the daily maximum and how many ran today."""
    from vibesynergy.coach_runner import triggers

    most = triggers.max_runs(cfg)
    return {
        "limited": most is not None,
        "max_runs": triggers.update_limit(rt, cfg)["max_runs"],
        "max_runs_limit": triggers.MAX_RUNS_LIMIT,
        "runs_today": triggers.runs_today(rt),
        "debounce_minutes": int(triggers.collapse_window(cfg).total_seconds() // 60),
        "collapse_minutes": int(triggers.collapse_window(cfg).total_seconds() // 60),
    }


def models(rt, provider: str, *, force: bool = False) -> dict[str, Any]:
    """A provider's model list (#295): fetched now (``force``, the refresh button) or when the
    kept one is older than ``catalog.TTL``."""
    if provider not in runner_settings.PROVIDERS:
        raise SettingsError("Choose one of the listed providers.")
    found = catalog.refresh(rt, provider) if force else catalog.refresh_if_stale(rt, provider)
    return {"provider": provider, **found}


def save_settings(rt, changes: dict[str, Any]) -> dict[str, Any]:
    runner_settings.save(rt, changes)
    return overview(rt)


TestRunError = runner_schedule.TestRunError


def test_run(rt, job: str) -> dict[str, Any]:
    runner_schedule.enqueue_test(rt, job)
    return overview(rt)


def redo_insight(rt, activity_id: str) -> dict[str, Any]:
    """Write the public insight for one activity again (#158): a new entry with its own
    idempotency key; the newest wins and the earlier one stays in the coach log."""
    return runner_schedule.enqueue_insight_redo(rt, activity_id)


def resend(rt, job: str) -> dict[str, Any]:
    """Mail the newest report of ``job`` again (Coach → Settings → Last runs). Free."""
    from vibesynergy.coach_runner import report
    from vibesynergy.store.schema import coach_run

    with rt.engine.connect() as conn:
        run = (
            conn.execute(
                select(coach_run)
                .where(coach_run.c.job == job, coach_run.c.entry_id.is_not(None))
                .order_by(coach_run.c.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        entry = (
            conn.execute(
                select(coach_decision_log).where(coach_decision_log.c.id == run["entry_id"])
            )
            .mappings()
            .first()
            if run
            else None
        )
    if run is None or entry is None:
        raise TestRunError("There is no report to send again yet.")
    from vibesynergy.query import daily_advice

    state = daily_advice.version_state(rt, entry["id"])
    if state is not None and state["status"] != "current":
        # Only what is current is sent (#115): a replaced version is not mailed again.
        raise TestRunError("This report was replaced by a newer version; it is not sent again.")
    if not report.send(rt, job, run["for_date"], dict(entry), by_mail=True):
        raise TestRunError("Mail is not set up: see Settings → Alerts.")
    return overview(rt)


def set_key(rt, key: str, provider: str = "anthropic") -> dict[str, Any]:
    runner_settings.set_api_key(rt, key, provider=provider)
    return overview(rt)


def clear_key(rt, provider: str = "anthropic") -> dict[str, Any]:
    runner_settings.clear_api_key(rt, provider=provider)
    return overview(rt)


SignInError = signin.OAuthError


def signin_start(rt, provider: str, *, session_id: str | None) -> dict[str, Any]:
    """Begin a sign-in (#399): the link and short code to type there (OpenAI), or the address
    the browser goes to."""
    if provider not in signin.PROVIDERS:
        raise SignInError("unknown_provider", "Choose one of the listed providers.")
    return signin.start(rt, provider, session_id=session_id)


def signin_poll(rt, provider: str, *, session_id: str | None) -> dict[str, Any]:
    """One check on a device sign-in: its state, and the settings once it is linked."""
    if provider not in signin.PROVIDERS:
        raise SignInError("unknown_provider", "Choose one of the listed providers.")
    state = signin.poll(rt, provider, session_id=session_id)
    return {"state": state, **({"overview": overview(rt)} if state == "linked" else {})}


def signin_unlink(rt, provider: str) -> dict[str, Any]:
    """Forget the linked account here and revoke it at the provider where it can (#399)."""
    if provider not in signin.PROVIDERS:
        raise SignInError("unknown_provider", "Choose one of the listed providers.")
    outcome = signin.unlink(rt, provider)
    runner_settings.switch_off_without_access(rt)
    return {**overview(rt), "unlinked": {"provider": provider, **outcome}}


def report(rt, entry_id: int, tr=None, *, shared: bool = False) -> dict[str, Any]:
    """One coach entry with its replies, for the report page the mail links to. A daily
    advice has its one view (``advice_view``, #147): the page's title and header.
    ``shared``: for a share link, which opens what the messages page shows."""
    from vibesynergy.query.coach_workouts import COACH_FEED_ENTRY_TYPES, _coach_row, shown_on_feed

    wanted = [coach_decision_log.c.id == entry_id]
    if shared:
        wanted += [
            coach_decision_log.c.entry_type.in_(tuple(COACH_FEED_ENTRY_TYPES)),
            shown_on_feed(),
        ]
    with rt.engine.connect() as conn:
        row = conn.execute(select(coach_decision_log).where(*wanted)).mappings().first()
    if row is None:
        raise LookupError("no such coach entry")
    entry = _coach_row(dict(row))
    from vibesynergy.query import daily_advice

    # Where this report stands in its day thread (#115): a notice links here, and an
    # older version says it was replaced and by which one.
    thread = daily_advice.version_state(rt, entry_id)
    from vibesynergy.i18n import ENGLISH
    from vibesynergy.query import advice_view

    tr = tr or ENGLISH
    shown = advice_view.view(rt, dict(row), tr)
    entry["advice_view"] = shown
    # The sessions it lists, linked to their workout or activity (#181), read now.
    advice_view.with_session_links(rt, [entry])
    day = daily_advice.advice_day(dict(row)) if shown and not shown["second_opinion"] else None
    return {
        "entry": entry,
        "view": shown,
        # The day's versions, newest first, for "earlier versions" on the page.
        "versions": daily_advice.versions(daily_advice._entries(rt, day), tr) if day else [],
        "replies": coach_replies.for_entries(rt.engine, [entry_id])[entry_id],
        "thread": {**thread, "changed_because": daily_advice.changed_because(dict(row))}
        if thread
        else None,
    }


# The harness over MCP: the same tasks, runs and Test now as Coach → Settings. ------


def harness_tasks(rt) -> list[dict[str, Any]]:
    """Every registry task with its switch, schedule, provider, model and last run, and the
    chat's own lines ("Plan in the chat", "Chat summary") with their model."""
    data = overview(rt)
    cfg = runner_settings.load(rt)
    out = []
    for entry in data["registry"]:
        task = entry["id"]
        spec = data["tasks"].get(task) or {}
        sched = data["schedule"].get(task)
        run = data["last_runs"].get(task)
        out.append(
            {
                **entry,
                "on": sched["on"] if sched else spec.get("on", True),
                "schedule": sched,
                **_handled_by(cfg, task),
                **_runs_on(cfg, task, spec),
                "last_run": run,
            }
        )
    for task, follows in runner_settings.LINE_TASKS.items():
        spec = cfg.tasks.get(task) or {}
        out.append(
            {
                "id": task,
                "status": "live",
                "runs": "model",
                "follows": follows,
                **(
                    {"on": spec.get("on") is not False}
                    if task in runner_settings.EVENT_TASKS
                    else {}
                ),
                **_handled_by(cfg, task),
                **_runs_on(cfg, task, {}),
            }
        )
    return out


def _handled_by(cfg, task: str) -> dict[str, Any]:
    """Who handles a task (#643): ``builtin`` (the API coach), ``mcp`` (the athlete's own AI
    agent: the API run is skipped, the agent acts on ``coach.due``) or ``both`` (the first
    entry with the idempotency key wins). Only for a task an agent can do."""
    if task not in handler.CHOOSABLE:
        return {}
    return {"handler": handler.of(cfg, task)}


def _runs_on(cfg, task: str, spec: dict[str, Any]) -> dict[str, Any]:
    """The provider, model and thinking level a task runs on now."""
    if task not in runner_settings.TASKS:
        return {"provider": spec.get("provider"), "model": spec.get("model")}
    found = runner_settings.choice(cfg, task)
    return {
        "provider": found["provider"],
        "model": found["model"],
        "reasoning": found["reasoning"],
    }


def harness_runs(rt, task: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
    """The run log, newest first: status, cost, what was preloaded, the contract result."""
    from vibesynergy.store.schema import coach_run

    limit = min(max(int(limit), 1), 50)
    stmt = select(coach_run).order_by(coach_run.c.started_at.desc(), coach_run.c.id.desc())
    if task:
        stmt = stmt.where(coach_run.c.job == task)
    with rt.engine.connect() as conn:
        rows = conn.execute(stmt.limit(limit)).mappings().all()
    return [
        {
            "id": r["id"],
            "task": r["job"],
            "run_key": r["run_key"],
            "for_date": r["for_date"].isoformat(),
            "trigger": r["trigger"],
            "status": r["status"],
            "model": r["model"],
            "started_at": r["started_at"].isoformat(),
            "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None,
            "turns": r["turns"],
            "cost_usd": round(r["cost_usd"], 4),
            "output_tokens": r["output_tokens"],
            "stop_reason": r["stop_reason"],
            "error": r["error"],
            "entry_id": r["entry_id"],
            "harness": r["harness"],
        }
        for r in rows
    ]
