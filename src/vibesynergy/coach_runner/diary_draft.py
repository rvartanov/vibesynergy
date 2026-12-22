"""The AI coach's draft of a diary entry or a calendar item from one short text (#463).

One model call without tools (``one_call``), counted as a coach run (harness task
``diary_draft``). The call never raises: without an AI coach, over the budget or on any failure
the answer says why (``state``) and the portal opens the plain fields with the athlete's text
kept. The text is never logged.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from vibesynergy import ai_view
from vibesynergy.coach_runner import one_call
from vibesynergy.coach_runner.model import ModelClient
from vibesynergy.query import chat as chat_q
from vibesynergy.query import diary_draft as draft_q

TASK = "diary_draft"
MAX_TOKENS = 600
MAX_TEXT = 2000

OK = one_call.OK
OFF = one_call.OFF
BUDGET = one_call.BUDGET
FAILED = one_call.FAILED


@ai_view.only
def draft(
    rt,
    text: Any,
    today: date,
    hint: str | None = None,
    client: ModelClient | None = None,
    context_day: date | None = None,
) -> dict[str, Any]:
    """``{"state": ok|off|budget|failed, "draft": {...} | None}`` for the athlete's words.
    ``context_day`` is the day the athlete is looking at (Quick add on the calendar)."""
    words = chat_q.clean_text(text)[:MAX_TEXT]
    if not words:
        return {"state": FAILED, "draft": None}
    state, result = one_call.ask(
        rt,
        TASK,
        draft_q.instruction(today, context_day),
        words,
        lambda answer: draft_q.clean(answer, today, hint),
        max_tokens=MAX_TOKENS,
        client=client,
    )
    return {"state": state, "draft": result}
