"""Which services are linked and where an AI agent does what (#625, docs/design/linked-services.md).

VibeSynergy is no proxy to these services: each has its own MCP server, and Strava and
intervals.icu do not allow one. This module answers from what is stored here, never calls a
service, and never returns an account, an address of this install or an error text.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from vibesynergy.core.secrets import SecretStore
from vibesynergy.query import views

# In a dataset's last error: the login itself failed, so a new sign-in is needed.
LOGIN_ERRORS = ("AuthError", "not logged in", "invalid_grant", "401")

OK = "ok"
SIGN_IN_NEEDED = "sign_in_needed"
PAUSED = "paused"  # the service asked VibeSynergy to wait, until ``retry_at``
NOT_LINKED = "not_linked"


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    tools: tuple[str, ...]  # VibeSynergy's own tools that work with this service
    elsewhere: dict[str, str]  # the service's own door for an agent
    not_supported: tuple[dict[str, str], ...]


_NO_PROXY = "Free calls to its API through VibeSynergy"

SERVICES: tuple[Service, ...] = (
    Service(
        id="garmin",
        name="Garmin",
        tools=(
            "vibesynergy_refresh",
            "vibesynergy_garmin_retry",
            "vibesynergy_activity_publication_preview",
            "vibesynergy_activity_publish",
            "vibesynergy_activity_unpublish",
        ),
        elsewhere={
            "name": "Slurp, a separate MCP server for Garmin Connect",
            "url": "https://github.com/rvartanov/slurp-garmin-mcp",
            "note": "The full Garmin toolset; the athlete runs it and connects it to you.",
        },
        not_supported=(
            {"what": _NO_PROXY, "why": "Slurp already has the full toolset with its own rights."},
        ),
    ),
    Service(
        id="intervals_icu",
        name="intervals.icu",
        tools=("vibesynergy_refresh",),
        elsewhere={
            "name": "The MCP connector of intervals.icu",
            "url": "https://www.intervals.icu/connector/",
            "note": "Reads and writes; needs the intervals.icu Supporter plan. The athlete "
            "connects it to you.",
        },
        not_supported=(
            {
                "what": "Writing to the intervals.icu calendar.",
                "why": "VibeSynergy copies its own plan there: change the plan with the "
                "vibesynergy_plan_* tools and the copy follows, when the athlete has it on.",
            },
            {
                "what": _NO_PROXY,
                "why": "The API terms of intervals.icu do not allow an app to simply proxy it.",
            },
        ),
    ),
    Service(
        id="strava",
        name="Strava",
        tools=(
            "vibesynergy_refresh",
            "vibesynergy_activity_publication_preview",
            "vibesynergy_activity_publish",
            "vibesynergy_activity_unpublish",
        ),
        elsewhere={
            "name": "The Strava MCP Connector",
            "url": "https://support.strava.com/en-us/articles/15401531-strava-mcp-connector",
            "note": "Read only; needs a Strava subscription. The athlete connects it to you.",
        },
        not_supported=(
            {"what": _NO_PROXY, "why": "Strava's API policy does not allow a proxy."},
            {
                "what": "Reading what VibeSynergy got from Strava",
                "why": "Strava's API policy keeps its data out of an AI's context. The same "
                "workout from the watch or from the athlete's own Strava export is here.",
            },
            {
                "what": "Deleting an activity",
                "why": "Strava's API has no such operation; the athlete does it on Strava.",
            },
        ),
    ),
)


def overview(rt: Any) -> list[dict[str, Any]]:
    """One row per service: linked or not, its state, and the tools and texts above."""
    rows = []
    for service in SERVICES:
        status, retry_at = _status(rt, service.id)
        rows.append(
            {
                "service": service.id,
                "name": service.name,
                "linked": status != NOT_LINKED,
                "status": status,
                "retry_at": retry_at,
                "tools": list(service.tools),
                "elsewhere": dict(service.elsewhere),
                "not_supported": [dict(item) for item in service.not_supported],
            }
        )
    return rows


def _status(rt: Any, source: str) -> tuple[str, str | None]:
    if source not in rt.registry.enabled_ids() or not _login_stored(rt, source):
        return NOT_LINKED, None
    problems = views.sync_status(rt.engine, source)["problems"]
    if any(marker in (p["last_error"] or "") for p in problems for marker in LOGIN_ERRORS):
        return SIGN_IN_NEEDED, None
    if source == "strava":
        from vibesynergy.sources.strava.client import budget_wait

        waiting = budget_wait(SecretStore(rt.settings.secrets_dir, source))
        if waiting:
            return PAUSED, waiting["until"]
    return OK, None


def _login_stored(rt: Any, source: str) -> bool:
    if source == "intervals_icu":
        from vibesynergy.sources.intervals_icu import credentials

        return bool(credentials.status(rt.settings.secrets_dir)["set"])
    return bool(SecretStore(rt.settings.secrets_dir, source).get("tokens"))
