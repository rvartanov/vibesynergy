"""MCP tools: data management (split from mcp/server.py)."""

from __future__ import annotations

import logging
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError

from vibesynergy.core.timeutil import Window
from vibesynergy.mcp.identity import current_scopes
from vibesynergy.mcp.server import (
    ICU_WRITE,
    OPEN,
    READ,
    ToolKit,
    _date,
)
from vibesynergy.query import (
    catalog,
    views,
)

log = logging.getLogger(__name__)


def register(kit: ToolKit) -> None:
    rt = kit.rt
    engine = kit.engine
    tool = kit.tool
    window = kit.window
    envelope = kit.envelope

    # Data management --------------------------------------------------------------------

    @tool(READ, "read")
    def vibesynergy_sync_status(source: str | None = None) -> dict[str, Any]:
        """Per dataset: fetch timestamps/errors, current archive processing errors/pending
        counts, and fetched range. Fetch success is not proof of complete metric coverage."""
        return envelope(views.sync_status(engine, source))

    def _access(name: str) -> dict[str, Any]:
        """Whether this connection may call one tool, and what it lacks if not."""
        from vibesynergy.mcp import roles

        scope = kit.server.vibesynergy_tool_scopes[name]
        missing = [] if scope in current_scopes() else [f"scope {scope}"]
        role, policy = roles.current(engine), roles.WRITE_POLICY.get(name)
        try:
            roles.check_tool(name, role)
        except roles.RoleError:
            missing.append("role")
        found: dict[str, Any] = {"tool": name, "allowed": not missing}
        if missing:
            found["missing"] = missing
        elif policy == roles.APPROVAL and role == roles.PRIMARY:
            found["needs"] = "approval_id"
        return found

    @tool(READ, "read")
    def vibesynergy_linked_services() -> dict[str, Any]:
        """Which outside services (Garmin, intervals.icu, Strava) are linked, and where to
        do what with each. Per service: linked, status (ok, sign_in_needed, paused until
        retry_at, not_linked), here (VibeSynergy's own tools for it; allowed says whether
        this connection may call it, missing names the scope or role it lacks), elsewhere
        (the service's own MCP server, which the athlete connects to you) and not_supported
        with the reason. VibeSynergy does not pass on free API calls. Per dataset details:
        vibesynergy_sync_status."""
        from vibesynergy.query import linked_services

        rows = linked_services.overview(rt)
        for row in rows:
            row["here"] = [_access(name) for name in row.pop("tools")]
        return envelope({"services": rows})

    @tool(READ, "read")
    def vibesynergy_data_quality(limit: int = 200) -> dict[str, Any]:
        """Read-only audit of Strava/Garmin activity linking: unlinked near-duplicates and
        same-source groups that should not exist."""
        from vibesynergy.query import data_quality

        return envelope(data_quality.activity_quality(engine, limit=limit))

    @tool(READ, "read")
    def vibesynergy_latency(limit: int = 20) -> dict[str, Any]:
        """Recent activity delivery stages and delays, including finish to first dashboard query.
        Provider upload before notification is outside VibeSynergy's control; absent stages are
        null.
        """
        from vibesynergy.query import latency

        return envelope(latency.recent(engine, limit))

    @tool(READ, "read")
    def vibesynergy_coverage(
        metrics: list[str],
        period: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        """Days with data per month for each metric (default period all), to spot gaps
        before an analysis."""
        catalog.check_metrics(engine, metrics)
        span = window(period, start, end, "all")
        return envelope(views.coverage(engine, metrics, span), span=span, metrics=metrics)

    @tool(READ, "read")
    def vibesynergy_metric_status(
        metric: str,
        source: str,
        dataset: str,
        start: str,
        end: str,
        previous_version: str | None = None,
    ) -> dict[str, Any]:
        """Observed daily metric values, units, coverage and source-stage freshness.
        A matching previous_version yields unchanged only for a current comparison."""
        span = Window(_date(start), _date(end))
        return envelope(
            views.metric_status(
                engine, metric, source, dataset, span, previous_version=previous_version
            ),
            span=span,
            metrics=[metric],
        )

    @tool(OPEN, "sync")
    def vibesynergy_refresh(source: str | None = None, period: str = "today") -> dict[str, Any]:
        """Queue an immediate sync (default: all sources, today). Returns job ids; the data
        arrives within minutes. Use when the user says data is missing or stale."""
        span = window(period, None, None, "today")
        sources = [source] if source else rt.registry.enabled_ids()
        jobs = {}
        for sid in sources:
            payload = {"source": sid, "dataset": None, "window": str(span)}
            jobs[sid] = rt.jobs.enqueue(
                "sync", payload, priority=10, dedupe_key=f"sync:{sid}:None:{span}"
            )
        return envelope({"queued": jobs}, span=span)

    @tool(ICU_WRITE, "plan.write")
    def vibesynergy_garmin_retry(
        session_id: str | None = None,
        scope: Literal["session", "plan"] = "session",
        job_id: int | None = None,
    ) -> dict[str, Any]:
        """Send a planned session to Garmin again when it did not arrive (the portal shows
        which; vibesynergy_plan and vibesynergy_today carry the watch check). Pass
        session_id: only that session is retried, nothing else is touched, the plan does not
        change, and retrying twice never leaves two workouts on Garmin (one already on
        Garmin is not sent again). Returns status queued with a job_id, delivered (Garmin's
        own calendar lists it; this is not the watch having synced), failed with a reason
        (the session has no steps or exercise block, is not in the delivery window, or Garmin
        refused it), or unverified (Garmin's calendar could not be read). Call again with the
        same session_id and the job_id to see how the retry ended. scope="plan" without a
        session_id retries the whole plan, like Try again in the portal; use it only when
        the athlete asks for that."""
        from vibesynergy.query import garmin_strength

        if scope == "plan":
            if session_id:
                raise ToolError('scope "plan" retries everything: leave session_id out')
            return envelope(garmin_strength.retry_plan(rt, job_id))
        if not session_id or not session_id.strip():
            raise ToolError('pass the session_id to retry, or scope="plan" to retry the whole plan')
        return envelope(garmin_strength.retry_session(rt, session_id.strip(), job_id))
