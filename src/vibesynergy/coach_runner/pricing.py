"""Cost of a model response, from the usage the API returns.

OpenRouter reports the cost of each answer itself (``usage.cost``); that figure counts as it
is, and its list prices (from the fetched model list) are the estimate when it is missing.

List prices per model (USD per million tokens); Sonnet 5 and Haiku 4.5 since 8-11 for the model
choice in Coach → Settings, the 5.5 Sonnet and Haiku since #260 for lighter tasks. The runner
adds these up per run and per calendar month to enforce the monthly cap. Prices are the API
list prices; the console bill is the real figure, this is the runner's own estimate to stop in
time.

Prompt caching (#260): a cache write costs 1.25x the input price for the 5-minute cache and
2x for the 1-hour cache; a read costs the model's ``cache_read`` price (0.05x to 0.1x of
input). The usage splits the writes by TTL (``cache_creation``); the counters keep their total
in ``cache_write`` and the 1-hour share in ``cache_write_1h``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

WRITE_5M = 1.25  # x the input price
WRITE_1H = 2.0

PER_MTOK = {
    "input": 4.00,
    "output": 20.00,
    "cache_write": 5.00,  # 5-minute cache write
    "cache_read": 0.20,
}
BY_MODEL = {
    "claude-opus-5-6": PER_MTOK,
    "claude-opus-5-5": PER_MTOK,
    "claude-sonnet-5-6": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
    "claude-sonnet-5": {"input": 3.00, "output": 15.00, "cache_write": 3.75, "cache_read": 0.30},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01},
    "claude-haiku-4-5-20251001": {
        "input": 1.00,
        "output": 5.00,
        "cache_write": 1.25,
        "cache_read": 0.10,
    },
}
# Google (Gemini), paid tier, standard, from ai.google.dev/pricing (read 07-12-2026). Google
# caches on its own and charges no cache write: a write is priced as input. Where a price
# rises on 01-01-2027 the higher one is used, and Gemini 3.1 Pro has its price for prompts up
# to 200k tokens: the cap stops in time rather than late. Thinking tokens are output.


def _google(inp: float, out: float, read: float) -> dict[str, float]:
    return {"input": inp, "output": out, "cache_write": inp, "cache_read": read}


BY_MODEL.update(
    {
        "gemini-4-carbon": _google(4.00, 20.00, 0.20),
        "gemini-4-argon": _google(4.00, 20.00, 0.20),
        "gemini-4-neon": _google(3.00, 15.00, 0.15),
        "gemini-4-hydrogen": _google(1.50, 7.50, 0.075),
        "gemini-3.8-flash": _google(1.50, 7.50, 0.15),
        "gemini-3.6-flash": _google(1.50, 7.50, 0.15),
        "gemini-3.5-flash-lite": _google(0.30, 2.50, 0.03),
        "gemini-3.1-pro-preview": _google(2.00, 12.00, 0.20),
        "gemini-3.1-flash-lite": _google(0.25, 1.50, 0.025),
        "gemini-3-flash-preview": _google(0.50, 3.00, 0.05),
        "gemini-2.5-flash-lite": _google(0.10, 0.40, 0.01),
    }
)
# OpenAI (developers.openai.com, model pages) and xAI (docs.x.ai), standard tier, read
# 26-12-2026. Above 272k (OpenAI) and 200k (xAI) prompt tokens a call costs more than this.
BY_MODEL.update(
    {
        "gpt-6.3-astra": {"input": 8.0, "output": 40.0, "cache_write": 10.0, "cache_read": 0.4},
        "gpt-6.2-sol": {"input": 2.0, "output": 10.0, "cache_write": 2.5, "cache_read": 0.1},
        "gpt-6.1-terra": {"input": 1.0, "output": 5.0, "cache_write": 1.25, "cache_read": 0.05},
        "gpt-6-luna": {"input": 0.1, "output": 0.5, "cache_write": 0.125, "cache_read": 0.01},
        "gemini-helium": _google(1.50, 7.50, 0.15),
        "grok-4.7": {"input": 2.0, "output": 6.0, "cache_write": 2.0, "cache_read": 0.5},
        "grok-4.6": {"input": 2.0, "output": 6.0, "cache_write": 2.0, "cache_read": 0.5},
        "grok-4.5": {"input": 2.0, "output": 6.0, "cache_write": 2.0, "cache_read": 0.3},
    }
)
COUNTERS = ("input", "output", "cache_write", "cache_read")


def dearest() -> dict[str, float]:
    """The highest known price per counter, over every model in ``BY_MODEL``: for an answer
    whose provider said nothing of what it used, so the monthly cap counts it high."""
    found = dict(PER_MTOK)
    for listed in BY_MODEL.values():
        for key, value in listed.items():
            found[key] = max(found.get(key, 0.0), value)
    return found


def prices(model: str | None, listed: Mapping[str, float] | None = None) -> dict[str, float]:
    """USD per million tokens for ``model``: ``listed`` (the provider's own list price,
    OpenRouter) when given, else ``BY_MODEL``; an unknown model gets the dearest, to stop in
    time. ``cache_write_1h`` is 2x the input price."""
    found = dict(listed) if listed else dict(BY_MODEL.get(model or "", PER_MTOK))
    found["cache_write_1h"] = found["input"] * WRITE_1H
    return found


def tokens(usage: Mapping[str, Any] | None) -> dict[str, int]:
    """The counters from an API ``usage`` object (missing ones are 0): the four totals and
    ``cache_write_1h``, the part of ``cache_write`` that went to the 1-hour cache."""
    usage = usage or {}

    def count(key: str, source: Mapping[str, Any] = usage) -> int:
        try:
            return max(0, int(source.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    split = usage.get("cache_creation")
    split = split if isinstance(split, Mapping) else {}
    write = count("cache_creation_input_tokens")
    out = {
        "input": count("input_tokens"),
        "output": count("output_tokens"),
        "cache_write": write,
        "cache_read": count("cache_read_input_tokens"),
        "cache_write_1h": min(write, count("ephemeral_1h_input_tokens", split)),
    }
    # The cost the provider reported with the answer (OpenRouter's ``usage.cost``), in
    # millionths of a dollar so the counters stay whole numbers.
    reported = usage.get("cost_usd")
    if isinstance(reported, int | float) and not isinstance(reported, bool) and reported >= 0:
        out["reported_micro_usd"] = round(float(reported) * 1_000_000)
    return out


def columns(counts: Mapping[str, int]) -> dict[str, int]:
    """The counters under the names a run row has them."""
    return {f"{key}_tokens": counts[key] for key in COUNTERS}


def cost_usd(
    counts: Mapping[str, int],
    model: str | None = None,
    listed: Mapping[str, float] | None = None,
) -> float:
    """The dollars of one answer: what the provider reported where it did, else the tokens
    at the model's price (``prices``)."""
    if "reported_micro_usd" in counts:
        return int(counts["reported_micro_usd"]) / 1_000_000
    found = prices(model, listed)
    long = int(counts.get("cache_write_1h", 0) or 0)
    short = max(0, int(counts.get("cache_write", 0) or 0) - long)
    total = (
        counts.get("input", 0) * found["input"]
        + counts.get("output", 0) * found["output"]
        + short * found["cache_write"]
        + long * found["cache_write_1h"]
        + counts.get("cache_read", 0) * found["cache_read"]
    )
    return total / 1_000_000
