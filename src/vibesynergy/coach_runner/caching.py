"""Prompt caching for the AI coach runner (#260): one shared prefix, kept warm when it pays.

**One shared prefix.** Every AI call of a family starts with the same bytes: the tool
definitions (sorted by name), the MCP guide and the athlete's stable context (the profile,
thresholds and notes, the communication rule and the coach memory; ``context.PREFIX_BLOCKS``).
Nothing in it changes per run: no date, no run id, no fresh data. There is one family per
group of tasks shown the same tools (``task_tools``, AI cost part B): ``coach`` for the day's
advice, so a morning run warms the cache for a check-in run; ``report``, ``measure``,
``replan`` and ``kb``; a tool outside a task's own scopes is refused when called. The
``insight`` (the public line) gets its own, smaller tool set without private tools (INS-2; it
has its own model choice anyway, and a cache never crosses models), the chat its own list.

**Breakpoints** (Anthropic; at most four, a longer TTL before a shorter one):

1. the end of the shared prefix (``ttl`` below, 1 hour by default);
2. the end of the task's prompt with its harness rules, which differ per task;
3. the moving breakpoint at the end of the conversation (5 minutes; ``model.request_options``),
   so every turn of a run reads the turns before it.

After the breakpoints comes the run's own context: the start message with the day, the
safety block, recent words, the day thread and the rest of the task's chain. Continuity
comes from the coach log and memory: each run writes its decisions, the next run gets them
back in compact form. There is no ever-growing transcript.

**TTL** (Coach → Settings, ``caching.ttl``): "auto" chooses per prefix from the measured
start-to-start gaps of the last ``HISTORY_DAYS`` days: the 1-hour cache costs 2x the input to
write, the 5-minute one 1.25x, a read 0.05x to 0.1x, so the 1-hour cache wins when enough
runs follow each other within the hour but not within five minutes. Without enough history
it is 1 hour (runs cluster: event re-runs, the check-in after the morning run, insights after
a publish).

**Keep warm** (Anthropic only, ``caching.keep_warm``, on by default): shortly before the
1-hour prefix expires, during the athlete's active hours (the contact window's times), when
a next call is expected within the next hour (a scheduled report, a queued run, or runs at
that time of day on most of the last days), and only when one read of the prefix costs less
than the expected saving on writing it again, the scheduler queues a ``keep_warm`` call: the
same tools and system with a one-character question and ``max_tokens`` 0. It bills one cache
read and refreshes the lifetime; it is a ``coach_run`` row (job ``keep_warm``), so it counts
toward the monthly limit and shows in the report with its cost against the write it saved.

**Other providers** cache an identical start of the request on their own; the stable prefix
helps them the same way. OpenAI gets ``prompt_cache_key``, xAI a conversation id header, a
local server its own cache fields when switched on (``model.OpenAICompatClient``). No keep
warm there: their cache lifetime is set by the provider.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from typing import Any

from sqlalchemy import select

from vibesynergy import ai_view
from vibesynergy.coach_runner import context, pricing, registry
from vibesynergy.core.timeutil import utc_now

log = logging.getLogger(__name__)

FAMILIES = ("coach", "insight")
CHAT = "chat"
KEEP_WARM_JOB = "keep_warm"
KEEP_WARM_TRIGGER = "keep_warm"
TTLS = {"5m": timedelta(minutes=5), "1h": timedelta(hours=1)}
HISTORY_DAYS = 14
MIN_GAPS = 5  # fewer measured gaps than this: the 1-hour cache
LEAD = timedelta(minutes=10)  # keep warm this long before the prefix expires
LIKELY = 0.5  # a next call is expected at this chance or more
PLACEHOLDER = "."  # the keep-warm's question; never answered (max_tokens 0)
CACHE_KEY = "vibesynergy-coach"  # OpenAI's prompt_cache_key, xAI's conversation id
# Scheduled reports that run whenever their day comes (the others only on a condition).
ALWAYS_SCHEDULED = ("morning", "evening", "weekly", "monthly", "kb")
# The guide's first paragraph sends an AI app to the coach handbook. The chat has its working
# method in its own prompt and rules, so that long read is left out.
CHAT_GUIDE_START = (
    "Your working method is in your instructions below; vibesynergy_coach_handbook is the "
    "protocol for AI apps from outside and adds nothing to an ordinary answer.\n\n"
)
STABLE_HEAD = (
    "Vaste context over de atleet (verandert alleen als de atleet of jij hem wijzigt; de "
    "context van deze run staat in het startbericht):"
)


def family(job: str) -> str:
    """The task's family (``task_tools``): tasks that are shown the same tools share a prefix.
    The chat (#382) has its own tool list (``coach_runner.chat.CHAT_TOOLS``), so its own
    prefix; it is not kept warm (its calls follow the athlete, not a schedule)."""
    from vibesynergy.coach_runner import task_tools

    return task_tools.family(job)


def offer_scopes(fam: str) -> frozenset[str]:
    """The tool scopes every task of a family is shown (the shared tool definitions)."""
    from vibesynergy.coach_runner.tools import COACH_SCOPES, INSIGHT_SCOPES

    if fam == "insight":
        return INSIGHT_SCOPES
    scopes = set(COACH_SCOPES)
    for task in registry.TASKS:
        if task.id not in ("insight", "chat") and task.runs == "model":
            scopes |= set(task.scopes)
    return frozenset(scopes)


def control(ttl: str) -> dict[str, str]:
    return {"type": "ephemeral", "ttl": "1h"} if ttl == "1h" else {"type": "ephemeral"}


def digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass
class Prefix:
    """The shared prefix of one family, as sent, with a fingerprint per part."""

    family: str
    tools: list[dict[str, Any]]
    blocks: list[dict[str, Any]]  # the shared system blocks, without cache markers
    parts: dict[str, str]  # part name: short hash (tools, guide, every stable block)
    fingerprint: str
    chars: int
    context_blocks: list[dict[str, Any]] = field(default_factory=list)

    def system(self, ttl: str | None) -> list[dict[str, Any]]:
        """The shared blocks with the breakpoint at their end (none without caching)."""
        out = [dict(b) for b in self.blocks]
        if ttl:
            out[-1]["cache_control"] = control(ttl)
        return out

    @property
    def tokens_estimate(self) -> int:
        return self.chars // 4


def build_prefix(rt, fam: str, tools: list[dict[str, Any]], day: date) -> Prefix:
    """The shared prefix: the tools as given (the family's offer, sorted), the MCP guide and
    the stable context. ``day`` only gives the age in the profile."""
    from vibesynergy.mcp.server import GUIDE

    guide = CHAT_GUIDE_START + GUIDE.split("\n\n", 1)[1] if fam == CHAT else GUIDE

    found = context.stable(rt, day)
    stable_text = f"{STABLE_HEAD}\n{found['text']}"
    blocks = [{"type": "text", "text": guide}, {"type": "text", "text": stable_text}]
    parts = {"tools": digest(tools), "guide": digest(guide)}
    parts |= {name: digest(text) for name, text in found["parts"].items()}
    tools_text = json.dumps(tools, sort_keys=True, ensure_ascii=False)
    return Prefix(
        family=fam,
        tools=tools,
        blocks=blocks,
        parts=parts,
        fingerprint=digest({"tools": tools, "system": blocks}),
        chars=len(tools_text) + len(guide) + len(stable_text),
        context_blocks=found["blocks"],
    )


# --- the TTL ----------------------------------------------------------------------------------


def _starts(rt, since: datetime, *, jobs: tuple[str, ...] | None, fam: str, model: str | None):
    """When the family's runs started, oldest first; ``model`` None: on any model."""
    from vibesynergy.store.schema import coach_run

    stmt = (
        select(coach_run.c.job, coach_run.c.run_key, coach_run.c.started_at)
        .where(coach_run.c.started_at >= since)
        .order_by(coach_run.c.started_at)
    )
    if model is not None:
        stmt = stmt.where(coach_run.c.model == model)
    with rt.engine.connect() as conn:
        rows = conn.execute(stmt).all()
    out = []
    for job, run_key, started in rows:
        if job == KEEP_WARM_JOB:
            mine = str(run_key).startswith(f"{fam}-")
        elif fam == CHAT and str(run_key).startswith("summary-"):
            mine = False  # the rolling summary has its own request, without this prefix
        else:
            mine = family(job) == fam and (jobs is None or job in jobs)
        if mine and started is not None:
            out.append(_aware(started))
    return out


def _aware(moment: datetime) -> datetime:
    from datetime import UTC

    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _ratio(model: str) -> float:
    found = pricing.prices(model)
    return found["cache_read"] / found["input"] if found["input"] else 0.1


def pick_ttl(gaps: list[timedelta], model: str) -> tuple[str, str]:
    """(ttl, why) from start-to-start gaps: the cheaper expected cost per call of a 5-minute
    and a 1-hour cache entry, with the model's read price."""
    if len(gaps) < MIN_GAPS:
        return "1h", "not enough runs measured yet"
    read = _ratio(model)
    within_5m = sum(g <= TTLS["5m"] for g in gaps) / len(gaps)
    within_1h = sum(g <= TTLS["1h"] for g in gaps) / len(gaps)
    short = within_5m * read + (1 - within_5m) * pricing.WRITE_5M
    long = within_1h * read + (1 - within_1h) * pricing.WRITE_1H
    share = f"{round(within_1h * 100)}% of the runs follow within the hour"
    return ("1h", share) if long < short else ("5m", share)


def choose_ttl(rt, cfg, job: str, model: str, now: datetime | None = None) -> dict[str, str]:
    """The TTL of the shared prefix and of the task's prompt block, and why."""
    setting = (getattr(cfg, "caching", None) or {}).get("ttl", "auto")
    if setting in TTLS:
        return {"prefix": setting, "job": setting, "why": "set in Coach → Settings"}
    now = now or utc_now()
    since = now - timedelta(days=HISTORY_DAYS)
    fam = family(job)

    def gaps(starts: list[datetime]) -> list[timedelta]:
        return [b - a for a, b in pairwise(starts)]

    measured = gaps(_starts(rt, since, jobs=None, fam=fam, model=model))
    if fam == CHAT and len(measured) < MIN_GAPS:
        # The chat runs on one model at a time and its rhythm is the athlete's: after a
        # change of model the gaps of before still say how soon he writes again.
        measured = gaps(_starts(rt, since, jobs=None, fam=fam, model=None))
        prefix, why = pick_ttl(measured, model)
        return {"prefix": prefix, "job": prefix, "why": why}
    prefix, why = pick_ttl(measured, model)
    own, _ = pick_ttl(gaps(_starts(rt, since, jobs=(job,), fam=fam, model=model)), model)
    if prefix == "5m":
        own = "5m"  # a 1-hour entry may not follow a 5-minute one
    return {"prefix": prefix, "job": own, "why": why}


# --- keep warm --------------------------------------------------------------------------------


def last_call(rt, fam: str, now: datetime | None = None) -> dict[str, Any] | None:
    """The newest call that used the family's shared prefix: its model, provider, TTL,
    fingerprint, when its last request started and how large the prefix is."""
    from vibesynergy.store.schema import coach_run

    now = now or utc_now()
    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(coach_run.c.harness, coach_run.c.model)
            .where(coach_run.c.updated_at >= now - TTLS["1h"] - LEAD, coach_run.c.turns > 0)
            .order_by(coach_run.c.updated_at.desc(), coach_run.c.id.desc())
            .limit(50)
        ).all()
    best: dict[str, Any] | None = None
    for harness, model in rows:
        cache = (harness or {}).get("cache") if isinstance(harness, dict) else None
        if not isinstance(cache, dict) or cache.get("family") != fam or not cache.get("last_call"):
            continue
        try:
            at = _aware(datetime.fromisoformat(cache["last_call"]))
        except (TypeError, ValueError):
            continue
        if best is None or at > best["at"]:
            best = {**cache, "at": at, "model": cache.get("model") or model}
    return best


def _scheduled(rt, cfg, fam: str, model: str, first: datetime, last: datetime) -> datetime | None:
    """The first always-running scheduled report of this family and model in (first, last]."""
    from vibesynergy.coach_runner import runner

    if fam != "coach":
        return None
    tz = runner.zone(rt)
    found: list[datetime] = []
    for job, spec in (cfg.schedule or {}).items():
        if job not in ALWAYS_SCHEDULED or not spec.get("on") or family(job) != fam:
            continue
        if runner.model_for(cfg, job) != model or runner.provider_for(cfg, job) != "anthropic":
            continue
        for offset in (0, 1):
            day = first.astimezone(tz).date() + timedelta(days=offset)
            if "monthday" in spec:
                if day.day != spec["monthday"]:
                    continue
            elif day.weekday() not in spec.get("days", []):
                continue
            at = datetime.combine(day, time.fromisoformat(spec["time"]), tzinfo=tz)
            if first < at <= last and runner.get_run(rt, job, day.isoformat()) is None:
                found.append(at)
    return min(found) if found else None


def _queued(rt, fam: str, first: datetime, last: datetime) -> bool:
    """A coach run of this family waits in the queue to start within (first, last]."""
    from vibesynergy.coach_runner import schedule
    from vibesynergy.store.schema import job as job_table

    with rt.engine.connect() as conn:
        rows = conn.execute(
            select(job_table.c.payload, job_table.c.run_after).where(
                job_table.c.kind == schedule.JOB, job_table.c.status == "queued"
            )
        ).all()
    for payload, run_after in rows:
        if not isinstance(payload, dict) or payload.get("job") == KEEP_WARM_JOB:
            continue
        if family(str(payload.get("job"))) != fam or run_after is None:
            continue
        if first < _aware(run_after) <= last:
            return True
    return False


def _history(rt, fam: str, model: str, first: datetime, last: datetime) -> float:
    """The share of the last ``HISTORY_DAYS`` days with a run of this family and model at
    this time of day (from ``first`` to ``last``, shifted a day back each time)."""
    days = 0
    hits = 0
    starts = _starts(rt, first - timedelta(days=HISTORY_DAYS + 1), jobs=None, fam=fam, model=model)
    for back in range(1, HISTORY_DAYS + 1):
        lo, hi = first - timedelta(days=back), last - timedelta(days=back)
        days += 1
        if any(lo < s <= hi for s in starts):
            hits += 1
    return hits / days if days else 0.0


def active(rt, now: datetime) -> bool:
    """The athlete's active hours: the contact window's times, also when it is off."""
    from vibesynergy.coach_runner import contact

    spec = {**contact.spec_for(rt), "on": True}
    return contact.is_open(spec, now.astimezone(contact.zone(rt)))


def decide(rt, cfg, fam: str, now: datetime | None = None) -> dict[str, Any]:
    """Whether to keep the family's prefix warm now: ``{"keep": bool, "why", ...}`` with the
    expected call, its chance and the cost of the keep-warm against a new cache write."""
    from vibesynergy.coach_runner.model import capabilities

    now = now or utc_now()
    out: dict[str, Any] = {"family": fam, "keep": False}
    if not (getattr(cfg, "caching", None) or {}).get("keep_warm", True):
        return {**out, "why": "switched off"}
    last = last_call(rt, fam, now)
    if last is None:
        return {**out, "why": "no recent call"}
    model = str(last.get("model") or "")
    if last.get("provider") != "anthropic" or "effort" not in capabilities("anthropic", model):
        return {**out, "why": "not available for this provider or model"}
    ttl = ((last.get("ttl") or {}).get("prefix")) or "5m"
    if ttl != "1h":
        return {**out, "why": "the prefix has the 5-minute cache"}
    expires = last["at"] + TTLS["1h"]
    out |= {"model": model, "expires": expires.isoformat(), "fingerprint": last.get("fingerprint")}
    if not expires - LEAD <= now < expires:
        return {**out, "why": "not about to expire"}
    if not active(rt, now):
        return {**out, "why": "outside the active hours"}
    until = now + TTLS["1h"]
    chance, reason = 0.0, ""
    if (at := _scheduled(rt, cfg, fam, model, expires, until)) is not None:
        chance, reason = 1.0, f"scheduled report at {at.isoformat()}"
    elif _queued(rt, fam, expires, until):
        chance, reason = 1.0, "a queued run"
    else:
        chance = _history(rt, fam, model, expires, until)
        reason = f"runs at this time on {round(chance * 100)}% of the last days"
    out |= {"chance": round(chance, 2), "expected": reason}
    if chance < LIKELY:
        return {**out, "why": "no call expected within the hour"}
    tokens = int(last.get("prefix_tokens") or 0)
    found = pricing.prices(model)
    keep_cost = (tokens * found["cache_read"] + len(PLACEHOLDER) * found["input"]) / 1e6
    write_cost = tokens * found["cache_write_1h"] / 1e6
    saving = chance * (write_cost - tokens * found["cache_read"] / 1e6)
    out |= {
        "prefix_tokens": tokens,
        "cost_usd": round(keep_cost, 6),
        "write_cost_usd": round(write_cost, 6),
    }
    if not keep_cost < saving:
        return {**out, "why": "a new cache write is not dearer"}
    from vibesynergy.coach_runner import runner

    if runner.over_budget(rt, cfg, now):
        return {**out, "why": "monthly limit reached"}
    return {**out, "keep": True, "why": reason}


def due(rt, cfg, now: datetime | None = None) -> list[dict[str, Any]]:
    """The keep-warm calls to queue now (the scheduler, every tick)."""
    from vibesynergy.coach_runner import runner

    now = now or utc_now()
    out = []
    for fam in FAMILIES:
        try:
            found = decide(rt, cfg, fam, now)
        except Exception:  # never stops the other runs
            log.exception("deciding the keep-warm failed")
            continue
        if not found["keep"]:
            continue
        expires = datetime.fromisoformat(found["expires"])
        run_key = f"{fam}-{expires.strftime('%Y%m%dT%H%M')}"
        if runner.get_run(rt, KEEP_WARM_JOB, run_key) is not None:
            continue
        out.append(
            {
                "job": KEEP_WARM_JOB,
                "run_key": run_key,
                "for_date": now.astimezone(runner.zone(rt)).date().isoformat(),
                "trigger": KEEP_WARM_TRIGGER,
                "payload": found,
            }
        )
    return out


@ai_view.only
def keep_warm(rt, run_key: str, for_date: date, payload: dict[str, Any], *, client=None):
    """One keep-warm call: the family's prefix, ``max_tokens`` 0. Skipped when the prefix
    changed since (nothing warm to keep) or the runner is off or over its limit."""
    from vibesynergy.coach_runner import catalog, full_ai, runner, task_tools
    from vibesynergy.coach_runner import settings as runner_settings
    from vibesynergy.coach_runner.model import ModelError, request_options
    from vibesynergy.coach_runner.tools import INSIGHT_TOOLS, ToolBox

    cfg = runner_settings.load(rt)
    if not cfg.enabled or not cfg.api_key_set:
        return runner.RunResult(status="off")
    if runner.over_budget(rt, cfg):
        return runner.RunResult(status="budget", stop="monthly_cap")
    from vibesynergy.coach_runner import signin

    if client is None and signin.linked(rt, "anthropic"):
        # A signed-in account pays from its plan: keeping the cache warm saves no money.
        return runner.RunResult(status="skipped", stop="signed_in")
    fam = str(payload.get("family") or "coach")
    model_name = str(payload.get("model") or "")
    offer = offer_scopes(fam)
    shown = task_tools.only(fam, starts=full_ai.held_by_runner(cfg.full_ai))
    box = ToolBox(rt, offer, only=INSIGHT_TOOLS if fam == "insight" else shown)
    local_day = utc_now().astimezone(runner.zone(rt)).date()
    prefix = build_prefix(rt, fam, box.definitions(), local_day)
    row, may_run = runner._claim(rt, KEEP_WARM_JOB, run_key, for_date, KEEP_WARM_TRIGGER)
    if not may_run:
        return runner.RunResult(status="skipped", run_id=row["id"])
    if prefix.fingerprint != payload.get("fingerprint"):
        runner._save(
            rt,
            row["id"],
            status="skipped",
            model=model_name,
            stop_reason="prefix_changed",
            finished_at=utc_now(),
            harness={"keep_warm": payload},
        )
        return runner.RunResult(status="skipped", run_id=row["id"], stop="prefix_changed")
    # Thinking settings do not touch the cached system and tools; any valid level does.
    spec = catalog.reasoning(rt, "anthropic", model_name)
    options = request_options("anthropic", model_name, catalog.resolve(spec, cfg.effort), spec)
    options.pop("cache_control", None)  # the breakpoint is on the prefix, not the question
    request = {
        "model": model_name,
        "max_tokens": 0,
        "system": prefix.system("1h"),
        "tools": prefix.tools,
        "messages": [{"role": "user", "content": PLACEHOLDER}],
        **options,
    }
    started = utc_now()
    try:
        response = runner._client(rt, client, "anthropic").create(request)
    except (ModelError, runner.RunnerError) as exc:
        runner._save(
            rt,
            row["id"],
            status="failed",
            model=model_name,
            error=str(exc)[:500],
            finished_at=utc_now(),
        )
        return runner.RunResult(status="failed", run_id=row["id"], error=str(exc))
    counts = pricing.tokens(response.get("usage"))
    cost = pricing.cost_usd(counts, model_name)
    measured = counts["cache_read"] + counts["cache_write"]  # the prefix, exactly
    runner._save(
        rt,
        row["id"],
        status="done",
        model=model_name,
        turns=1,
        input_tokens=counts["input"],
        output_tokens=counts["output"],
        cache_write_tokens=counts["cache_write"],
        cache_read_tokens=counts["cache_read"],
        cost_usd=round(cost, 6),
        stop_reason=response.get("stop_reason"),
        finished_at=utc_now(),
        harness={
            "cache": {
                "family": fam,
                "provider": "anthropic",
                "model": model_name,
                "fingerprint": prefix.fingerprint,
                "parts": prefix.parts,
                "ttl": {"prefix": "1h"},
                "last_call": started.isoformat(),
                "prefix_tokens": measured or prefix.tokens_estimate,
                "prefix_tokens_exact": bool(measured),
            },
            "keep_warm": payload,
        },
    )
    log.info("coach runner: kept the %s prefix warm, $%.4f", fam, cost)
    return runner.RunResult(status="done", run_id=row["id"], cost_usd=cost, turns=1)


# --- the report -------------------------------------------------------------------------------


def _provider(row: dict[str, Any]) -> str:
    harness = row.get("harness")
    cache = harness.get("cache") if isinstance(harness, dict) else None
    if isinstance(cache, dict) and cache.get("provider"):
        return str(cache["provider"])
    return "anthropic" if str(row.get("model") or "").startswith("claude") else "other"


def _segment_counts(part: dict[str, Any]) -> dict[str, Any]:
    """One model's part of a chat turn, as the token and cost fields of a run row."""
    fields = ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")
    return {
        **{name: int(part.get(name) or 0) for name in fields},
        "cost_usd": float(part.get("cost_usd") or 0),
    }


def _sums(rows: list[dict[str, Any]]) -> dict[str, Any]:
    sums = {
        "runs": len(rows),
        "input_tokens": sum(int(r["input_tokens"] or 0) for r in rows),
        "output_tokens": sum(int(r["output_tokens"] or 0) for r in rows),
        "cache_write_tokens": sum(int(r["cache_write_tokens"] or 0) for r in rows),
        "cache_read_tokens": sum(int(r["cache_read_tokens"] or 0) for r in rows),
        "cost_usd": round(sum(float(r["cost_usd"] or 0) for r in rows), 4),
    }
    prompt = sums["input_tokens"] + sums["cache_write_tokens"] + sums["cache_read_tokens"]
    # The share of the prompt read from the cache (what the provider reports as cached).
    sums["hit_rate"] = round(sums["cache_read_tokens"] / prompt, 4) if prompt else None
    return sums


def report(rt, start: datetime, end: datetime | None = None) -> dict[str, Any]:
    """Per task, provider, model and thinking level: runs, input, cache write and read
    tokens, cost and hit rate; the keep-warm calls with their cost against the writes they saved;
    and when the shared prefix was written again, with the parts that changed."""
    from vibesynergy.store.schema import coach_run

    end = end or utc_now()
    with rt.engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                select(coach_run)
                .where(
                    coach_run.c.started_at >= start,
                    coach_run.c.started_at < end,
                    coach_run.c.turns > 0,
                )
                .order_by(coach_run.c.started_at, coach_run.c.id)
            ).mappings()
        ]
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        harness = row.get("harness") if isinstance(row.get("harness"), dict) else {}
        segments = harness.get("segments")
        if isinstance(segments, list) and segments:
            # A chat turn that moved to the plan model within it (#421): each model's part
            # counts under that model, so one row is not charged for the whole turn.
            for part in segments:
                if not isinstance(part, dict):
                    continue
                key = (
                    row["job"],
                    str(part.get("provider") or _provider(row)),
                    str(part.get("model") or row.get("model") or ""),
                    str(part.get("reasoning") or ""),
                )
                groups.setdefault(key, []).append({**row, **_segment_counts(part)})
            continue
        # The model and the thinking level (#291).
        level = str(harness.get("reasoning") or "")
        groups.setdefault(
            (row["job"], _provider(row), str(row.get("model") or ""), level), []
        ).append(row)
    jobs = [
        {
            "job": job,
            "provider": provider,
            "model": model or None,
            "reasoning": level or None,
            **_sums(found),
        }
        for (job, provider, model, level), found in sorted(groups.items())
    ]
    warm = [r for r in rows if r["job"] == KEEP_WARM_JOB]
    real = [r for r in rows if r["job"] != KEEP_WARM_JOB]
    used = 0
    saved = 0.0
    for row in warm:
        decision = (row.get("harness") or {}).get("keep_warm") or {}
        fam = decision.get("family") or "coach"
        began = _aware(row["started_at"])
        follow = next(
            (
                r
                for r in real
                if family(r["job"]) == fam
                and r["model"] == row["model"]
                and began < _aware(r["started_at"]) <= began + TTLS["1h"]
            ),
            None,
        )
        if follow is not None:
            used += 1
            saved += float(decision.get("write_cost_usd") or 0) - float(row["cost_usd"] or 0)
    keep = {
        "calls": len(warm),
        "cost_usd": round(sum(float(r["cost_usd"] or 0) for r in warm), 4),
        "followed_by_a_run": used,
        "saved_usd": round(saved, 4),
        # The comparison each decision made: one read of the prefix against a new write.
        "last_decision": (warm[-1].get("harness") or {}).get("keep_warm") if warm else None,
    }
    rebuilds: list[dict[str, Any]] = []
    previous: dict[str, dict[str, Any]] = {}
    for row in rows:
        cache = (row.get("harness") or {}).get("cache")
        if not isinstance(cache, dict) or not cache.get("fingerprint"):
            continue
        fam = str(cache.get("family") or family(row["job"]))
        before = previous.get(fam)
        if before is not None and before.get("fingerprint") != cache["fingerprint"]:
            old, new = before.get("parts") or {}, cache.get("parts") or {}
            rebuilds.append(
                {
                    "at": _aware(row["started_at"]).isoformat(),
                    "family": fam,
                    "job": row["job"],
                    "changed": sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k)),
                }
            )
        previous[fam] = cache
    return {
        "from": start.isoformat(),
        "until": end.isoformat(),
        "jobs": jobs,
        "total": _sums(rows),
        "keep_warm": keep,
        "prefix_rebuilds": rebuilds[-10:],
    }
