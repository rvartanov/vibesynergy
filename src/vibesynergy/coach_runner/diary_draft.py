"""The AI coach's draft of a diary entry or a calendar item from one short text (#463).

One model call without tools, on the chat's own model; the cost is its own ``coach_run`` row
(job ``chat``, harness task ``diary_draft``), so it counts against the monthly limit like
every other call. The call never raises: without an AI coach, over the budget or on any
failure the answer says why (``state``) and the portal opens the plain fields with the
athlete's text kept. The text is never logged.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from vibesynergy.coach_runner import chat, pricing, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelClient, ModelError
from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import chat as chat_q
from vibesynergy.query import diary_draft as draft_q

log = logging.getLogger(__name__)

TASK = "diary_draft"
MAX_TOKENS = 600
MAX_TEXT = 2000

OK = "ok"
OFF = "off"
BUDGET = "budget"
FAILED = "failed"


def _text_of(response: dict[str, Any]) -> str:
    return "".join(
        b.get("text", "")
        for b in response.get("content") or []
        if isinstance(b, dict) and b.get("type") == "text"
    ).strip()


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
    why = chat.unavailable(rt)
    if why:
        return {"state": why, "draft": None}
    cfg = runner_settings.load(rt)
    pick = runner_settings.choice(cfg, chat.TASK)
    try:
        model = runner._client(rt, client, pick["provider"])
    except runner.RunnerError:
        return {"state": OFF, "draft": None}
    day = utc_now().astimezone(runner.zone(rt)).date()
    try:
        with chat._LOCK:
            run = chat._new_run(rt, f"draft-{utc_now().timestamp():.6f}", day, pick["model"])
            chat._SUMMARIES.add(run["id"])
        chat._save_run(rt, run["id"], harness={"task": TASK, "job": TASK})
    except Exception:
        log.warning("diary draft: no run row", exc_info=True)
        return {"state": FAILED, "draft": None}
    response: dict[str, Any] = {}
    state = FAILED
    result: dict[str, Any] | None = None
    try:
        response = model.create(
            {
                "model": pick["model"],
                "max_tokens": MAX_TOKENS,
                "system": [{"type": "text", "text": draft_q.instruction(today, context_day)}],
                "messages": [{"role": "user", "content": words}],
            }
        )
        result = draft_q.clean(_text_of(response), today, hint)
        state = OK if result else FAILED
    except ModelError as exc:
        response = {"usage": exc.usage or {}, "stop_reason": "error"}
        chat._save_run(rt, run["id"], status="failed", error=str(exc)[:500])
    except Exception as exc:
        chat._save_run(rt, run["id"], status="failed", error=f"crashed ({type(exc).__name__})")
        log.warning("diary draft failed (%s)", type(exc).__name__)
    finally:
        counts = pricing.tokens(response.get("usage"))
        cost = runner.run_cost(pick["provider"], model, counts, pick["model"])
        chat._save_run(
            rt,
            run["id"],
            turns=1,
            input_tokens=counts["input"],
            output_tokens=counts["output"],
            cache_write_tokens=counts["cache_write"],
            cache_read_tokens=counts["cache_read"],
            cost_usd=round(cost, 6),
            stop_reason=response.get("stop_reason"),
            finished_at=utc_now(),
        )
        with chat._LOCK:
            chat._SUMMARIES.discard(run["id"])
    if state == OK:
        chat._save_run(rt, run["id"], status="done")
    elif result is None and response.get("stop_reason") != "error":
        chat._save_run(rt, run["id"], status="failed", error="no usable draft")
    return {"state": state, "draft": result}
