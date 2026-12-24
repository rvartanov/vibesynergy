"""A plan change and the week notes it leaves behind (#788), as one operation.

A change that alters a week's sessions or hours and not its note makes the AI coach rewrite
that note. Whoever changes the plan (a portal route, a plan tool) calls ``carry_out`` with
the change; the harness's watcher (``coach_runner.replan``) stays behind this boundary.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def carry_out(
    rt: Any, change: Callable[[], dict[str, Any]], *, large: bool = False
) -> dict[str, Any]:
    """Run ``change`` and return its result with the weeks whose note no longer fits
    (``stale_notes``, ``queued``). A change that raises queues nothing; following the notes
    never fails the change. ``large``: a change of whole weeks (undoing a revision), so the AI
    coach also looks at the weeks themselves (#1002). Without a runtime only the change runs."""
    from vibesynergy.coach_runner import replan

    watch = replan.watch_notes(rt)
    out = change()
    if watch is not None and isinstance(out, dict):
        revision = out.get("revision")
        watch.finish(revision if isinstance(revision, int) else None, large=large)
        watch.merge_into(out)
    return out
