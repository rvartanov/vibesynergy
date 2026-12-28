"""How many items the raw archive holds per dataset, kept between requests (#931).

A page and every chat message ask it: does an item still wait to be processed, or did one
fail. Counting goes through the whole archive, years of it, while a sync only touches a few
datasets. So the counts are kept per dataset, and only a dataset that ``RawStore``, the one
writer of the archive, wrote to since is counted again. A write from another process, such as
a CLI command, is seen within ``MAX_AGE_S``.
"""

from __future__ import annotations

import threading
import time
import weakref
from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import Engine

MAX_AGE_S = 300.0

Dataset = tuple[str, str]  # source, dataset
Counts = dict[Dataset, dict[str, Any]]


class _Kept:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.counts: Counts = {}
        self.counted_at: float | None = None  # the last count of everything
        self.writes = 0
        self.written: dict[Dataset, int] = {}  # not counted since: the number of its last write


_KEPT: weakref.WeakKeyDictionary[Engine, _Kept] = weakref.WeakKeyDictionary()
_KEPT_LOCK = threading.Lock()


def touched(dataset: Dataset) -> None:
    """``RawStore`` writes to this dataset: call it before the commit (a count that runs now is
    not kept) and after it (a count that ran in between saw the old rows)."""
    with _KEPT_LOCK:
        every = list(_KEPT.values())
    for kept in every:  # the AI coach and a second runtime write over engines of their own
        with kept.lock:
            kept.writes += 1
            kept.written[dataset] = kept.writes


def current(engine: Engine, count: Callable[[Iterable[Dataset] | None], Counts]) -> Counts:
    """The counts now. ``count(datasets)`` counts these datasets, ``count(None)`` all."""
    with _KEPT_LOCK:
        kept = _KEPT.setdefault(engine, _Kept())
    with kept.lock:
        began, now = kept.writes, time.monotonic()
        whole = kept.counted_at is None or now - kept.counted_at >= MAX_AGE_S
        wanted = None if whole else list(kept.written)
        known = {} if whole else dict(kept.counts)
    if wanted == []:
        return known
    found = count(wanted)
    for dataset in wanted or ():
        known.pop(dataset, None)
    known.update(found)
    with kept.lock:
        if whole:
            kept.counts, kept.counted_at = dict(found), now
        else:
            for dataset in wanted or ():
                kept.counts.pop(dataset, None)
            kept.counts.update(found)
        kept.written = {d: at for d, at in kept.written.items() if at > began}
    return known
