"""A maximum heart rate that survives sensor artefacts.

An optical or strap sensor now and then reports a few samples far above anything the heart did
(a cadence lock, a loose strap, a crossed signal). The activity summary keeps that single
sample as ``max_hr``, so the summary maximum is not a safe thing to suggest as a maximum.
This module reads the per-second heart-rate stream instead:

1. Samples outside the physiological range are dropped.
2. A sample that stands more than ``SPIKE_BPM`` above the median of the samples around it
   (``CONTEXT_S`` seconds each side) is a spike and is dropped. A real maximum is reached by a
   climb, so its neighbours rise with it; a spike has calm neighbours.
3. The peak is the highest mean over any ``SUSTAIN_S`` seconds of what is left, so a value
   counts only when it was held for that long. In a stream with few samples one reading never
   stands for the whole window: it takes at least two, some seconds apart.

The rule and its sources are in docs/SOURCES.md ("Maximum heart rate from your streams").
"""

from __future__ import annotations

import itertools
import statistics
from collections.abc import Sequence

SUSTAIN_S = 10.0  # the peak is the best mean over this many seconds
CONTEXT_S = 15.0  # seconds either side that say what a sample is surrounded by
SPIKE_BPM = 12.0  # above the median of the surroundings by more than this: an artefact
MIN_COVERAGE = 0.7  # a window needs samples over this share of its length
HR_RANGE = (30.0, 230.0)  # outside this a sample cannot be a heart rate


def robust_peak(times: Sequence[float], hr: Sequence[float | None]) -> float | None:
    """The highest sustained heart rate of one stream (times in seconds), or None."""
    samples = [
        (float(t), float(h))
        for t, h in zip(times, hr, strict=False)
        if h is not None and HR_RANGE[0] <= float(h) <= HR_RANGE[1]
    ]
    if not samples:
        return None
    samples.sort()
    first = samples[0][0]  # from the start of the stream: epoch seconds are too large to compare
    samples = [(t - first, h) for t, h in samples]
    kept = _without_spikes(samples)
    return _best_window(kept)


def _without_spikes(samples: list[tuple[float, float]]) -> list[tuple[float, float]]:
    kept = []
    lo = hi = 0
    for i, (t, h) in enumerate(samples):
        while samples[lo][0] < t - CONTEXT_S:
            lo += 1
        while hi < len(samples) and samples[hi][0] <= t + CONTEXT_S:
            hi += 1
        around = [v for j, (_, v) in enumerate(samples[lo:hi], start=lo) if j != i]
        if around and h > statistics.median(around) + SPIKE_BPM:
            continue
        kept.append((t, h))
    return kept


def _best_window(samples: list[tuple[float, float]]) -> float | None:
    if not samples:
        return None
    best = None
    lo = 0
    total = 0.0
    # A sample covers the time to the next one, but never more than half of what a window
    # needs: with one reading a minute, a single reading must not pass as a held value.
    step = min(_typical_step(samples), SUSTAIN_S * MIN_COVERAGE / 2)
    for i, (t, h) in enumerate(samples):
        total += h
        while samples[lo][0] < t - SUSTAIN_S + 1e-9 and lo < i:
            total -= samples[lo][1]
            lo += 1
        count = i - lo + 1
        span = t - samples[lo][0] + step
        if span < SUSTAIN_S * MIN_COVERAGE or count * step < SUSTAIN_S * MIN_COVERAGE:
            continue
        mean = total / count
        if best is None or mean > best:
            best = mean
    return best


def _typical_step(samples: list[tuple[float, float]]) -> float:
    if len(samples) < 2:
        return 1.0
    gaps = [b[0] - a[0] for a, b in itertools.pairwise(samples) if b[0] > a[0]]
    return statistics.median(gaps) if gaps else 1.0
