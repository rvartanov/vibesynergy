"""Where the time went in a page request that took seconds (#931).

A page can wait on its own work, on another page or on a job in the same process, and the
access log does not tell which. While a read is slow, a sampler looks a few times a second at
what every thread runs. When the reply starts, one log line gives the route, how long it took,
how much the process computed meanwhile, and the places seen most. Function names and times
only: no parameters, ids or values."""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from types import FrameType

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger(__name__)

SLOW_S = 3.0  # a reply that starts later than this is logged
LOOK_AFTER_S = 0.5  # a request younger than this is not looked at
EVERY_S = 0.1
PLACES = 8
_PACKAGE = str(Path(__file__).resolve().parents[1]) + "/"
_WAITING = ("/threading.py", "/queue.py", "/selectors.py", "/concurrent/futures/thread.py")


def _place(frame: FrameType) -> str | None:
    """The innermost functions of ours a thread is in, outer first, and what they call. None
    for a thread that is idle or runs nothing of ours."""
    leaf = frame.f_code
    if leaf.co_filename.endswith(_WAITING):
        return None
    ours: list[str] = []
    at: FrameType | None = frame
    while at is not None and len(ours) < 3:
        name = at.f_code.co_filename
        if name.startswith(_PACKAGE) and name != __file__:
            ours.append(f"{Path(name).stem}.{at.f_code.co_name}")
        at = at.f_back
    if not ours:
        return None
    place = " > ".join(reversed(ours))
    if leaf.co_filename.startswith(_PACKAGE):
        return place
    return f"{place} > [{Path(leaf.co_filename).stem}.{leaf.co_name}]"


class _Request:
    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.cpu = time.process_time()
        self.looks = 0
        self.places: Counter[str] = Counter()


class SlowRequests:
    """ASGI wrapper; the sampler thread runs only while a read is under way."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._lock = threading.Lock()
        self._open: set[_Request] = set()
        self._sampling = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "GET":
            await self.app(scope, receive, send)
            return
        request = _Request()
        with self._lock:
            self._open.add(request)
            if not self._sampling:
                self._sampling = True
                threading.Thread(target=self._sample, name="slow-requests", daemon=True).start()

        async def answer(message: Message) -> None:
            if message["type"] == "http.response.start":
                self._done(request, scope)
            await send(message)

        try:
            await self.app(scope, receive, answer)
        finally:
            self._done(request, scope)

    def _done(self, request: _Request, scope: Scope) -> None:
        with self._lock:
            if request not in self._open:
                return
            self._open.discard(request)
        took = time.perf_counter() - request.start
        if took < SLOW_S:
            return
        route = getattr(scope.get("route"), "path", None) or "(no route)"
        places = "; ".join(
            f"{round(100 * n / request.looks)}% {place}"
            for place, n in request.places.most_common(PLACES)
        )
        log.warning(
            "slow request %s: %.1f s, the process computed %.1f s, %d looks: %s",
            route, took, time.process_time() - request.cpu, request.looks, places or "nothing seen",
        )  # fmt: skip

    def _sample(self) -> None:
        while True:
            time.sleep(EVERY_S)
            now = time.perf_counter()
            with self._lock:
                if not self._open:
                    self._sampling = False
                    return
                slow = [r for r in self._open if now - r.start >= LOOK_AFTER_S]
            if not slow:
                continue
            frames = sys._current_frames()  # pyright: ignore[reportPrivateUsage]
            seen = Counter(p for frame in frames.values() if (p := _place(frame)))
            del frames
            with self._lock:
                for request in slow:
                    if request in self._open:
                        request.looks += 1
                        request.places.update(seen)
