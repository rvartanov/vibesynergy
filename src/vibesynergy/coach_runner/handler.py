"""Who handles a task (#643): the built-in AI coach, the athlete's own AI agent, or both.

Saved per task in the runner settings (``tasks.<id>.handler``: ``builtin`` | ``mcp`` |
``both``; no migration, ``builtin`` when nothing is saved). A trigger is recorded as a
``coach.due`` event whoever handles the task (``trigger_inbox``); the handler only decides
whether the API run happens:

- ``builtin``: the API coach runs it, as before.
- ``mcp``: the API run is skipped (no cost, no model needed); the agent does it over MCP.
  A task the agent misses stays missed (``coach.run_missed``): a switched-off agent never
  spends API money unnoticed.
- ``both``: both may run; the first entry with the idempotency key wins, the other skips.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from vibesynergy.coach_runner import full_ai
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.mcp.scopes import LEGACY_SCOPE, expand_scopes
from vibesynergy.store.schema import mcp_pat, oauth_client

BUILTIN = "builtin"
MCP = "mcp"
BOTH = "both"
HANDLERS = (BUILTIN, MCP, BOTH)
DEFAULT = BUILTIN
# Tasks whose trigger lands in the inbox and that an agent can do: every task with a model
# except the check before a new advice (the built-in coach's own), the plan chat (the athlete's
# own function), the plan review and the internal review (independent of the AI coach) and the
# one that runs as code.
CHOOSABLE = tuple(
    task
    for task in runner_settings.TASKS
    if task not in runner_settings.CODE_TASKS
    and task
    not in ("advice_gate", "plan_chat", "plan_review", "plan_panel", *runner_settings.PANEL_JUDGES)
)
# A run the athlete asks for ("Test now", "write it again", "Update advice") is never skipped.
MANUAL_TRIGGERS = ("test", "redo", "manual")
CHAT = "chat"
WRITE_SCOPE = "coach.write"  # what an agent needs to do a task (write entries and answers)
NOT_CONNECTED = (
    "Connect your own AI agent over MCP first, with permission to write messages to you."
)


def of(cfg, task: str) -> str:
    """The handler of a task as saved (``builtin`` for a task without a choice). While full
    AI mode is active its holder handles every task (#844); the saved choice stays as it is."""
    spec = getattr(cfg, "full_ai", None) or {}
    if spec.get("active") and task in CHOOSABLE:
        return MCP if full_ai.held_by_app(spec) else BUILTIN
    value = (cfg.tasks.get(task) or {}).get("handler")
    return value if value in HANDLERS and task in CHOOSABLE else DEFAULT


def builtin_runs(cfg, task: str) -> bool:
    """Whether the API coach may run this task (not when the agent alone handles it)."""
    return of(cfg, task) != MCP


def agent_handles(cfg, task: str) -> bool:
    """Whether the athlete's own agent handles this task, alone or next to the API coach."""
    return of(cfg, task) != BUILTIN


def _may_write(scopes: Any) -> bool:
    """Whether a stored grant holds the coach write scope. A grant saved without scopes (or
    with the retired single scope) stands for the default set, which has it."""
    return WRITE_SCOPE in expand_scopes(scopes or [LEGACY_SCOPE])


def mcp_connected(rt) -> bool:
    """Whether an MCP connection that may write as a coach (``coach.write``) exists or ever
    existed: an app the athlete approved over OAuth, or a personal access token; one that was
    revoked or has expired since still counts. A connection that may only read does not: an
    agent cannot do a task with it."""
    with rt.engine.connect() as conn:
        tokens = conn.execute(select(mcp_pat.c.scopes)).all()
        apps = conn.execute(
            select(oauth_client.c.granted_scopes).where(oauth_client.c.approved_at.is_not(None))
        ).all()
    return any(_may_write(scopes) for (scopes,) in (*tokens, *apps))


def view(rt, cfg) -> dict[str, Any]:
    """What the Tasks page needs: the handler per choosable task, and whether the agent
    choices are open (an MCP connection that may write as a coach was made) or greyed with
    their reason."""
    connected = mcp_connected(rt)
    return {
        "tasks": {task: of(cfg, task) for task in CHOOSABLE},
        "connected": connected,
        "reason": None if connected else NOT_CONNECTED,
    }
