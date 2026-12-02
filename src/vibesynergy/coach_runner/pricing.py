"""Cost of a model response, from the usage the API returns.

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
    "claude-opus-5-5": PER_MTOK,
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
COUNTERS = ("input", "output", "cache_write", "cache_read")


def prices(model: str | None) -> dict[str, float]:
    """USD per million tokens for ``model``; an unknown model gets the dearest, to stop in
    time. ``cache_write_1h`` is 2x the input price."""
    found = dict(BY_MODEL.get(model or "", PER_MTOK))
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
    return {
        "input": count("input_tokens"),
        "output": count("output_tokens"),
        "cache_write": write,
        "cache_read": count("cache_read_input_tokens"),
        "cache_write_1h": min(write, count("ephemeral_1h_input_tokens", split)),
    }


def cost_usd(counts: Mapping[str, int], model: str | None = None) -> float:
    found = prices(model)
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
