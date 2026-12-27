"""One model call without tools, counted as a coach run (#463).

The shared way a short request to the AI coach goes out and is paid for: Today's say-it box
(``diary_draft``) and the coach setup sentence (``coach_setup``) both use it, so neither is a
second coach. The call runs on the chat's own model; its cost is its own ``coach_run`` row (job
``chat``, harness task = the caller's ``task``), so it counts against the monthly limit like
every other call. It never raises: without an AI coach, over the budget or on any failure the
state says why and the portal falls back to the plain controls. Nothing the athlete typed is
logged. The message can hold an image too (``lab_reader``); then a provider's own words about a
failure are not kept either, because they can repeat what was sent.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from vibesynergy import ai_view
from vibesynergy.coach_runner import catalog, chat, fallback, pricing, runner
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.coach_runner.model import ModelClient, ModelError, request_options
from vibesynergy.core.timeutil import utc_now

log = logging.getLogger(__name__)

OK = "ok"
OFF = "off"
BUDGET = "budget"
FAILED = "failed"


def text_of(response: dict[str, Any]) -> str:
    return "".join(
        b.get("text", "")
        for b in response.get("content") or []
        if isinstance(b, dict) and b.get("type") == "text"
    ).strip()


THINKING_TOKENS = 24_000  # room next to the answer: thinking counts as output


def thinking(rt, pick: dict[str, Any]) -> dict[str, Any]:
    """The request fields for the thinking level chosen for the task, fitted to the model."""
    spec = catalog.reasoning(rt, pick["provider"], pick["model"])
    level = catalog.resolve(spec, pick.get("reasoning"))
    options = request_options(pick["provider"], pick["model"], level, spec)
    options.pop("cache_control", None)  # one call: nothing reads the cache again
    return options


def call(
    rt,
    model: ModelClient,
    pick: dict[str, Any],
    system: Callable[[], str],
    words: Callable[[], str],
    max_tokens: int,
) -> tuple[str, str | None, dict[str, Any]]:
    """One call without tools for a queued run: ``(text, error, values)``. ``values`` are the
    run row's counts, cost and stop reason. A failed, empty or cut-off answer is an error, and
    so is a message (``system``, ``words``) that cannot be made: the run never stays open.
    ``max_tokens`` is for the answer; thinking gets its own room on top."""
    text, error = "", None
    try:
        options = thinking(rt, pick)
        room = max_tokens + (THINKING_TOKENS if options else 0)
        most = catalog.output_limit(rt, pick["provider"], pick["model"])
        response = model.create(
            {
                "model": pick["model"],
                "max_tokens": min(room, most or room),
                "system": [{"type": "text", "text": system()}],
                "messages": [{"role": "user", "content": words()}],
                **options,
            }
        )
        text = text_of(response)
        if not text:
            error = "no answer"
        elif response.get("stop_reason") == "max_tokens":
            error = "answer cut off"  # half an answer is not stored
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:500]
        response = {"usage": getattr(exc, "usage", None) or {}, "stop_reason": "error"}
        log.warning("one call failed (%s)", type(exc).__name__)
    counts = pricing.tokens(response.get("usage"))
    cost = runner.run_cost(pick["provider"], model, counts, pick["model"])
    return (
        text,
        error,
        {
            "turns": 1,
            "input_tokens": counts["input"],
            "output_tokens": counts["output"],
            "cache_write_tokens": counts["cache_write"],
            "cache_read_tokens": counts["cache_read"],
            "cost_usd": round(cost, 6),
            "stop_reason": response.get("stop_reason"),
        },
    )


@ai_view.only
def ask(
    rt,
    task: str,
    system: str,
    words: str | list[dict[str, Any]],
    parse: Callable[[str], Any],
    *,
    max_tokens: int | None,
    client: ModelClient | None = None,
) -> tuple[str, Any]:
    """``(state, parsed)``: state is ok, off, budget or failed; ``parsed`` is what ``parse``
    made of the answer (None when it found nothing usable, which is ``failed``). ``words`` is
    the message: a text, or content blocks with an image. Without ``max_tokens`` the
    provider's own maximum holds (the Messages format needs a number)."""
    why = chat.unavailable(rt)
    if why:
        return why, None
    cfg = runner_settings.load(rt)
    pick = runner_settings.choice(cfg, chat.TASK)
    try:
        model = runner._client(rt, client, pick["provider"])
    except runner.RunnerError:
        return OFF, None
    day = utc_now().astimezone(runner.zone(rt)).date()
    try:
        with chat._LOCK:
            # Two calls can start at the same moment (the pages of a scan): the key stays unique.
            key = f"{task}-{utc_now().timestamp():.6f}-{uuid4().hex[:8]}"
            run = chat._new_run(rt, key, day, pick["model"])
            chat._SUMMARIES.add(run["id"])
        chat._save_run(rt, run["id"], harness={"task": task, "job": task})
    except Exception:
        log.warning("%s: no run row", task, exc_info=True)
        return FAILED, None
    response: dict[str, Any] = {}
    state = FAILED
    result: Any = None
    try:
        response = model.create(
            {
                "model": pick["model"],
                **({"max_tokens": max_tokens} if max_tokens else {}),
                "system": [{"type": "text", "text": system}],
                "messages": [{"role": "user", "content": words}],
            }
        )
        result = parse(text_of(response))
        state = OK if result else FAILED
    except ModelError as exc:
        response = {"usage": exc.usage or {}, "stop_reason": "error"}
        # Behind a picture only our own words: a provider's text stands after the colon.
        said = str(exc)[:500] if isinstance(words, str) else str(exc).split(":")[0][:80]
        chat._save_run(rt, run["id"], status="failed", error=said)
    except Exception as exc:
        chat._save_run(rt, run["id"], status="failed", error=f"crashed ({type(exc).__name__})")
        log.warning("%s failed (%s)", task, type(exc).__name__)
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
        if fallback.fell(model):
            values = {"turns": 1, "cost_usd": round(cost, 6), **pricing.columns(counts)}
            harness = fallback.single({"task": task, "job": task}, model, values)
            chat._save_run(rt, run["id"], harness=harness)
        with chat._LOCK:
            chat._SUMMARIES.discard(run["id"])
    if state == OK:
        chat._save_run(rt, run["id"], status="done")
    elif result is None and response.get("stop_reason") != "error":
        chat._save_run(rt, run["id"], status="failed", error="no usable answer")
    return state, result
