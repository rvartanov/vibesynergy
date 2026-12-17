"""One way to turn a sample stream into time spans, shared by time in zones and own load.

A sample holds from its own time until the next sample (the value as recorded is held until
the next recording, a step convention). The span is capped at ``MAX_GAP_S``: a longer gap is a
pause, not effort. Spans of zero or negative length (a repeated time or a clock that steps
back), non-finite times and samples without a finite positive value are skipped; streams of
unequal length give no span at all.
"""

from __future__ import annotations

import math
from collections.abc import Iterator

MAX_GAP_S = 10.0


def valid_spans(times: list[float], values: list[float | None]) -> Iterator[tuple[float, float]]:
    """``(value, seconds)`` per sample that holds for a positive time to the next sample."""
    if len(times) != len(values):
        return
    for i in range(len(times) - 1):
        value = values[i]
        if value is None or not math.isfinite(value) or value <= 0:
            continue
        dt = times[i + 1] - times[i]
        if not math.isfinite(dt) or dt <= 0:
            continue
        yield value, min(dt, MAX_GAP_S)
