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

from sqlalchemy import func, select

from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.store.schema import mcp_pat, oauth_client

BUILTIN = "builtin"
MCP = "mcp"
BOTH = "both"
HANDLERS = (BUILTIN, MCP, BOTH)
DEFAULT = BUILTIN
# Tasks whose trigger lands in the inbox and that an agent can do: every task with a model
# except the check before a new advice (the built-in coach's own), the plan chat (the athlete's
# own function) and the one that runs as code.
CHOOSABLE = tuple(
    task
    for task in runner_settings.TASKS
    if task not in runner_settings.CODE_TASKS and task not in ("advice_gate", "plan_chat")
)
# A run the athlete asks for ("Test now", "write it again") is never skipped.
MANUAL_TRIGGERS = ("test", "redo")
CHAT = "chat"
NOT_CONNECTED = "Connect your own AI agent over MCP first."


def of(cfg, task: str) -> str:
    """The handler of a task as saved (``builtin`` for a task without a choice)."""
    value = (cfg.tasks.get(task) or {}).get("handler")
    return value if value in HANDLERS and task in CHOOSABLE else DEFAULT


def builtin_runs(cfg, task: str) -> bool:
    """Whether the API coach may run this task (not when the agent alone handles it)."""
    return of(cfg, task) != MCP


def agent_handles(cfg, task: str) -> bool:
    """Whether the athlete's own agent handles this task, alone or next to the API coach."""
    return of(cfg, task) != BUILTIN


def mcp_connected(rt) -> bool:
    """Whether any MCP connection has ever been made: an app that was approved over OAuth, or
    a personal access token (kept, or revoked since)."""
    with rt.engine.connect() as conn:
        tokens = conn.scalar(select(func.count()).select_from(mcp_pat))
        apps = conn.scalar(
            select(func.count())
            .select_from(oauth_client)
            .where(oauth_client.c.approved_at.is_not(None))
        )
    return bool(tokens or apps)


def view(rt, cfg) -> dict[str, Any]:
    """What the Tasks page needs: the handler per choosable task, and whether the agent
    choices are open (an MCP connection exists) or greyed with their reason."""
    connected = mcp_connected(rt)
    return {
        "tasks": {task: of(cfg, task) for task in CHOOSABLE},
        "connected": connected,
        "reason": None if connected else NOT_CONNECTED,
    }
