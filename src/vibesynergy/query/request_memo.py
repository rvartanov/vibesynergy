"""A memo that lives for one portal request (#594).

Several figures are asked for again and again while one page is built: the days a note tags
as sick (once per baseline) and the threshold timeline (once per planned week). Inside
``scope()`` such a value is computed once and shared; outside a scope ``once`` just calls the
function, so jobs, the CLI and tests behave as before.

The portal opens a scope for every read (GET) request, so nothing is shared between two
requests and a value never outlives the data it was read from. A write that could change a
memoised value calls ``forget()``.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_memo: ContextVar[dict[Hashable, Any] | None] = ContextVar("vibesynergy_request_memo", default=None)


@contextmanager
def scope() -> Iterator[None]:
    """Open an empty memo for the code run inside (a request)."""
    token = _memo.set({})
    try:
        yield
    finally:
        _memo.reset(token)


def active() -> bool:
    return _memo.get() is not None


def once[T](key: Hashable, compute: Callable[[], T]) -> T:
    """The value for ``key``: computed on the first call in this scope, shared after."""
    memo = _memo.get()
    if memo is None:
        return compute()
    try:
        return memo[key]
    except KeyError:
        value = memo[key] = compute()
        return value


def known(key: Hashable) -> bool:
    """Whether this scope already holds ``key``."""
    return key in (_memo.get() or {})


def forget() -> None:
    """Drop what this scope holds: call it after a write the memoised values depend on."""
    memo = _memo.get()
    if memo is not None:
        memo.clear()
