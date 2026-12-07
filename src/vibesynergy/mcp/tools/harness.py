"""MCP tools: the AI harness. Its tasks, its run log, and one run now.

The same as Coach → Settings: an AI app (an assistant, a routine) can see which tasks of
the AI coach exist, how they ran, and start one, without being the AI coach itself.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from vibesynergy.mcp.server import READ, WRITE, ToolKit
from vibesynergy.query import chat, coach_runner


def register(kit: ToolKit) -> None:
    rt = kit.rt
    tool = kit.tool
    envelope = kit.envelope

    @tool(READ, "read")
    def vibesynergy_harness_tasks() -> dict[str, Any]:
        """The AI coach's tasks: trigger, context chain, approval, switch, schedule, provider,
        model and last run (with what was preloaded and the output-contract result)."""
        return envelope({"tasks": coach_runner.harness_tasks(rt)})

    @tool(READ, "read")
    def vibesynergy_harness_runs(task: str | None = None, limit: int = 10) -> dict[str, Any]:
        """The run log, newest first (at most 50): status, cost, turns, error, the entry it
        wrote, and ``harness`` (context blocks loaded, contract issues). ``task`` narrows it."""
        return envelope({"runs": coach_runner.harness_runs(rt, task, limit)})

    @tool(READ, "read")
    def vibesynergy_chat_history(
        session_id: int | None = None,
        before: int | None = None,
        limit: int = 20,
        list_sessions: bool = False,
    ) -> dict[str, Any]:
        """The athlete's chat with the AI coach in VibeSynergy (#382): one permanent main
        session and extra sessions he started on their own page. Without ``session_id``
        the main session, else that session: its rolling summary of the older conversation
        and a page of messages, oldest first (at most 100; ``before`` is a message's
        ``seq`` to page back, ``has_more`` says whether older ones exist). Each message has
        role (user or assistant), text, the page it was sent from, and for an answer its
        status (done, running, stopped, limit, budget or failed), its cost, its model level
        and the tools used in that turn (with the undo of a change it applied). Read it to
        know what the athlete and the AI coach agreed; null session when the chat was never
        used. ``list_sessions``: instead, every session (main and extra, also those set
        aside) with its id, title, dates, number of messages and the start of its summary."""
        if list_sessions:
            return envelope(chat.session_list(rt.engine))
        try:
            found = chat.history(rt.engine, session_id=session_id, before=before, limit=limit)
        except LookupError as exc:
            raise ToolError("There is no chat session with this id.") from exc
        return envelope(found)

    @tool(WRITE, "coach.write")
    def vibesynergy_harness_run(task: str, activity_id: str | None = None) -> dict[str, Any]:
        """Start one run of a report task now, like Test now in Coach → Settings. It costs
        like any run and mails the report. The AI coach must be switched on (Coach via API).
        task="insight" with activity_id (e.g. 'garmin:123') writes that activity's public
        insight again: a new entry with its own idempotency key, the newest wins, the
        earlier one stays in the coach log, and automatic publication updates the block."""
        try:
            if activity_id is not None:
                if task != "insight":
                    raise coach_runner.TestRunError("activity_id goes with task insight only.")
                return envelope({"queued": task, **coach_runner.redo_insight(rt, activity_id)})
            coach_runner.test_run(rt, task)
        except coach_runner.TestRunError as exc:
            raise ToolError(str(exc)) from exc
        return envelope({"queued": task})
