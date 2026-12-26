"""The gate before a new version of the day's advice (AI cost proposal, PR A).

New data during the day makes a new version of the advice (``coach_runner.triggers``). Most of
those versions say the same as the one before, at the price of a full advice run. Before such a
run the gate decides whether it is worth it:

1. A fixed rule, free: a change in the night's sleep-check mark alone makes no new version.
2. One short call to the task "Advice check" (``TASK``), on a light model the athlete chose:
   the current advice, what changed and the new data of today and recovery, and the question
   "does this change the advice?". ``RUN`` lets the advice run go ahead; ``SKIP`` keeps the
   advice as it is.

The gate never stops what must not wait or what the athlete did himself: a note, pain or an
injury, the check-in and a reply always run. Without a model chosen for the task, with the
task switched off, over the monthly limit, or on any failure or unclear answer, the advice
run goes ahead as before (fail open). Each call is its own ``coach_run`` row (job
``advice_gate``), so its cost counts against the monthly limit and shows on its task card.
The decision is kept per state of the data (``triggers.STATE_DOC``), so the same data is
never asked about twice.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any

from sqlalchemy import insert, select, update

from vibesynergy import ai_view
from vibesynergy.coach_runner.model import SHORT_OUTPUT, ModelClient
from vibesynergy.core.timeutil import utc_now
from vibesynergy.store.schema import coach_run

log = logging.getLogger(__name__)

TASK = "advice_gate"
TRIGGER = "event"
MAX_DATA_CHARS = 6000
MAX_ADVICE_CHARS = 1500

# Changes the gate never holds back: they must not wait, or the athlete made them himself.
ALWAYS = frozenset({"note", "injury", "checkin", "reply"})
# Changes that alone make no new version, without asking a model.
FREE_SKIP = frozenset({"sleep_check"})

RUN = "run"
SKIP = "skip"

INSTRUCTION = """You decide whether new data changes an athlete's training advice for the day
enough to write a new version of it. A new version costs a full run of the AI coach.

Answer RUN when the new data could change what the athlete should do (train as planned,
easier, shorter, rest, another session) or a safety point: a worse night or HRV, a workout
done much harder, longer or different from the plan, a missed or moved session, a plan change
for the day or the next.

Answer SKIP when the advice still holds: a workout done as planned, a small change in a
number, data that only confirms what the advice says.

Reply with one line: RUN or SKIP, a colon, and a reason of at most 12 words."""


def applies(changes: list[str]) -> bool:
    """Whether the gate may hold back a run for these changes."""
    return bool(changes) and not (ALWAYS & set(changes))


def free_skip(changes: list[str]) -> bool:
    return bool(changes) and set(changes) <= FREE_SKIP


def ready(rt, cfg) -> bool:
    """A model is chosen for the task, the task is on, and the month's limit is not reached."""
    from vibesynergy.coach_runner import runner
    from vibesynergy.coach_runner import settings as runner_settings

    if (cfg.tasks.get(TASK) or {}).get("on") is False:
        return False
    if not runner_settings.chosen(runner_settings.choice(cfg, TASK)):
        return False
    return not runner.over_budget(rt, cfg)


def _advice_text(rt, target: date) -> str:
    from vibesynergy.query import daily_advice

    found = daily_advice._entries(rt, target)
    return str(found[0].get("text") or "")[:MAX_ADVICE_CHARS] if found else ""


def _data(rt, today: date) -> str:
    from vibesynergy.coach_runner import context

    cache: dict[str, Any] = {}
    found = {
        "today": context._today(rt, today, cache),
        "recovery": context._recovery(rt, today, cache),
    }
    return json.dumps(found, default=str, ensure_ascii=False)[:MAX_DATA_CHARS]


def question(rt, target: date, today: date, changes: list[str]) -> str:
    """What the model is asked: the current advice, what changed, the data now."""
    return (
        f"Advice for {target.isoformat()} (today is {today.isoformat()}):\n"
        f"{_advice_text(rt, target) or '(no advice text)'}\n\n"
        f"What changed since it was written: {', '.join(changes)}\n\n"
        f"The data now:\n{_data(rt, today)}"
    )


def parse(text: str) -> tuple[str, str] | None:
    """(RUN or SKIP, the reason), or None for an answer that is neither."""
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    word, _, reason = line.partition(":")
    word = word.strip().strip("*").upper()
    if word not in ("RUN", "SKIP"):
        return None
    return (RUN if word == "RUN" else SKIP), reason.strip()[:200]


def _text_of(response: dict[str, Any]) -> str:
    return "".join(
        b.get("text", "")
        for b in response.get("content") or []
        if isinstance(b, dict) and b.get("type") == "text"
    ).strip()


def _new_run(rt, run_key: str, day: date, model: str) -> int:
    from vibesynergy.coach_runner import restart

    now = utc_now()
    with rt.engine.begin() as conn:
        return conn.execute(
            insert(coach_run)
            .values(
                job=TASK,
                run_key=run_key,
                for_date=day,
                trigger=TRIGGER,
                status="running",
                attempts=1,
                model=model,
                started_at=now,
                updated_at=now,
                turns=0,
                input_tokens=0,
                output_tokens=0,
                cache_write_tokens=0,
                cache_read_tokens=0,
                cost_usd=0.0,
                harness=restart.stamp({"task": TASK, "job": TASK}),
            )
            .returning(coach_run.c.id)
        ).scalar_one()


def _save_run(rt, run_id: int, **values: Any) -> None:
    values.setdefault("updated_at", utc_now())
    with rt.engine.begin() as conn:
        conn.execute(update(coach_run).where(coach_run.c.id == run_id).values(**values))


@ai_view.only
def decide(
    rt,
    cfg,
    target: date,
    today: date,
    changes: list[str],
    run_key: str,
    client: ModelClient | None = None,
) -> dict[str, Any]:
    """``{"decision": run|skip, "reason", "by": rule|model|none}``. Never raises."""
    if free_skip(changes):
        return {"decision": SKIP, "reason": "sleep check only", "by": "rule"}
    if not applies(changes) or not ready(rt, cfg):
        return {"decision": RUN, "reason": "", "by": "none"}
    from vibesynergy.coach_runner import fallback, pricing, runner
    from vibesynergy.coach_runner import settings as runner_settings

    with rt.engine.connect() as conn:
        seen = conn.scalar(
            select(coach_run.c.id).where(coach_run.c.job == TASK, coach_run.c.run_key == run_key)
        )
    if seen is not None:
        return {"decision": RUN, "reason": "asked before", "by": "none"}
    pick = runner_settings.choice(cfg, TASK)
    try:
        model = runner._client(rt, client, pick["provider"])
        asked = question(rt, target, today, changes)
        run_id = _new_run(rt, run_key, today, pick["model"])
    except Exception as exc:
        log.warning("advice gate not asked (%s)", type(exc).__name__)
        return {"decision": RUN, "reason": "", "by": "none"}
    response: dict[str, Any] = {}
    found: tuple[str, str] | None = None
    try:
        response = model.create(
            {
                "model": pick["model"],
                "max_tokens": SHORT_OUTPUT,
                "system": [{"type": "text", "text": INSTRUCTION}],
                "messages": [{"role": "user", "content": asked}],
            }
        )
        found = parse(_text_of(response))
    except Exception as exc:
        log.warning("advice gate failed (%s)", type(exc).__name__)
        response = {"usage": getattr(exc, "usage", None) or {}, "stop_reason": "error"}
    counts = pricing.tokens(response.get("usage"))
    cost = runner.run_cost(pick["provider"], model, counts, pick["model"])
    decision, reason = found or (RUN, "")
    _save_run(
        rt,
        run_id,
        status="done" if found else "failed",
        error=None if found else "no clear answer",
        turns=1,
        input_tokens=counts["input"],
        output_tokens=counts["output"],
        cache_write_tokens=counts["cache_write"],
        cache_read_tokens=counts["cache_read"],
        cost_usd=round(cost, 6),
        stop_reason=response.get("stop_reason"),
        finished_at=utc_now(),
        harness=fallback.single(
            {"task": TASK, "job": TASK, "changes": changes, "decision": decision},
            model,
            {"turns": 1, "cost_usd": round(cost, 6), **pricing.columns(counts)},
        ),
    )
    return {"decision": decision, "reason": reason, "by": "model" if found else "none"}
