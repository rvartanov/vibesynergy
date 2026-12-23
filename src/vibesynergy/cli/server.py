"""Signal-aware Uvicorn server for the combined VibeSynergy service."""

from __future__ import annotations

import contextlib
import os
import signal
import sys
import threading
from collections.abc import Generator
from types import FrameType

import uvicorn
from uvicorn.server import HANDLED_SIGNALS

# Seconds a computing thread may keep the interpreter once another thread asks for it.
SWITCH_INTERVAL = 0.0005


def keep_pages_responsive() -> None:
    """Let page requests in between the jobs that run in this same process.

    SQLite gives up the interpreter lock at every row it reads. While a job computes, each row
    then waits one switch interval, 5 ms by default: a page that reads a thousand rows would
    stand still for seconds. A shorter interval costs the job a little and keeps pages moving.
    """
    sys.setswitchinterval(SWITCH_INTERVAL)


class ServiceServer(uvicorn.Server):
    EXIT_DEADLINE = 14.0

    def __init__(self, config: uvicorn.Config, stop: threading.Event) -> None:
        super().__init__(config)
        self._stop = stop
        self.portal_server: uvicorn.Server | None = None
        self._exit_watchdog_started = False

    def _force_exit(self) -> None:
        # A running AI coach turn first gets its safe point and records it (#422): at most
        # DRAIN_SECONDS + HARD_SECONDS, at once when none runs; systemd allows 90 seconds.
        from vibesynergy.coach_runner import restart

        restart.wait_for_turns()
        threading.Event().wait(self.EXIT_DEADLINE)
        # The signal handler starts this only after setting stop. A synchronous AnyIO
        # worker can outlive Uvicorn and Python will otherwise wait for it forever.
        os._exit(0)

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        # Stop queue claims and scheduling as soon as shutdown begins, rather than after
        # Uvicorn has waited for open HTTP connections and application shutdown.
        self._stop.set()
        from vibesynergy.coach_runner import restart

        restart.request_stop()  # AI coach turns end at their next safe point
        if not self._exit_watchdog_started:
            self._exit_watchdog_started = True
            threading.Thread(target=self._force_exit, name="shutdown-deadline", daemon=True).start()
        if self.portal_server is not None:
            self.portal_server.should_exit = True
        super().handle_exit(sig, frame)

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        original = {sig: signal.signal(sig, self.handle_exit) for sig in HANDLED_SIGNALS}
        try:
            yield
        finally:
            for sig, handler in original.items():
                signal.signal(sig, handler)
        # Uvicorn normally re-raises the signal here. This command has completed a
        # controlled shutdown, so return success to both the entry point and uv run.
