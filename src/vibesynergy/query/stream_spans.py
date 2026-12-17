"""One way to turn a sample stream into time spans, shared by time in zones and own load.

A sample holds from its own time until the next sample (the value as recorded is held until
the next recording, a step convention). The span is capped at ``MAX_GAP_S``: a longer gap is a
pause, not effort. Spans of zero or negative length (a repeated time or a clock that steps
back) and samples without a positive value are skipped.
"""

from __future__ import annotations

from collections.abc import Iterator

MAX_GAP_S = 10.0


def valid_spans(times: list[float], values: list[float | None]) -> Iterator[tuple[float, float]]:
    """``(value, seconds)`` per sample that holds for a positive time to the next sample."""
    for i in range(min(len(times), len(values)) - 1):
        value = values[i]
        dt = times[i + 1] - times[i]
        if value is None or value <= 0 or dt <= 0:
            continue
        yield value, min(dt, MAX_GAP_S)
