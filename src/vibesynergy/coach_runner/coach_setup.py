"""The AI coach's proposal for the coach's setup from one sentence (#463).

One model call without tools (``one_call``), counted as a coach run (harness task
``coach_setup``). The answer is a diff the athlete reads; nothing is changed here
(``query.coach_setup.apply`` does that, one line at a time, on the athlete's tap). Without an AI
coach, over the budget or on any failure the answer says why (``state``) and the page keeps its
plain controls. The sentence is never logged.
"""

from __future__ import annotations

from typing import Any

from vibesynergy import ai_view
from vibesynergy.coach_runner import one_call, report
from vibesynergy.coach_runner.model import ModelClient
from vibesynergy.query import chat as chat_q
from vibesynergy.query import coach_runner as runner_q
from vibesynergy.query import coach_setup as setup_q

TASK = "coach_setup"
MAX_TOKENS = 600
MAX_TEXT = 1000


@ai_view.only
def propose(rt, text: Any, client: ModelClient | None = None) -> dict[str, Any]:
    """``{"state": ok|off|budget|failed, "changes": [...], "cost_change_usd", "cost_known"}``."""
    empty: dict[str, Any] = {"changes": [], "cost_change_usd": 0.0, "cost_known": True}
    words = chat_q.clean_text(text)[:MAX_TEXT]
    if not words:
        return {"state": one_call.FAILED, **empty}
    lang = report.language(rt.settings, rt.engine)
    state, result = one_call.ask(
        rt,
        TASK,
        setup_q.instruction(rt, lang),
        words,
        lambda answer: setup_q.clean(answer, rt, runner_q.cache_report(rt)),
        max_tokens=MAX_TOKENS,
        client=client,
    )
    return {"state": state, **(result or empty)}
