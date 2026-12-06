"""Reading RunSynergy through its MCP server (#166): the MCP client over streamable HTTP.

RunSynergy's MCP is the contract it maintains, so VibeSynergy uses the ``mcp`` client
rather than any page or private API. Only the runner tools of step 1 are read; they are
read-only on RunSynergy's side and never mark anything as read:

* ``mijn_loopgroepen``: the running groups and the role in each (``loper``, ``coach``, …);
* ``mijn_vandaag`` (``slug``): today's group training and start time;
* ``mijn_schema`` (``slug``, ``week``): one week of the runner's schedule;
* ``mijn_resultaten`` (``slug``): Cooper tests and race results;
* ``mijn_berichten`` (``slug``): group messages and the runner's own talks with the group coach.

Coach tools (step 2: the groups he coaches, today with attendance) are not read yet:
:data:`COACH_TOOLS` is the hook for that. Until then the calendar link carries the group
trainings he gives.

One sync opens one MCP session for all its calls. A ``401`` means the access token was
refused: the caller refreshes it and tries once more.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

import anyio
import httpx2

from vibesynergy.sources.runsynergy import mcp_link

# RunSynergy step 2 (coach and assistant tools). Read once RunSynergy offers them to this
# link; until then the group trainings he gives come from the calendar link.
COACH_TOOLS: tuple[str, ...] = ()
TIMEOUT_S = 30.0


class Unauthorized(Exception):
    """RunSynergy refused the access token (HTTP 401)."""


class ToolFailed(Exception):
    """A tool answered with an error (for example: not a runner in that group)."""


Call = tuple[str, dict[str, Any]]


def async_client(token: str, on_status: Callable[[int], None]) -> httpx2.AsyncClient:
    """The HTTP client the MCP transport uses (tests swap it for the fake server)."""

    async def hook(response: httpx2.Response) -> None:
        on_status(response.status_code)

    return httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {token}", "User-Agent": "VibeSynergy"},
        timeout=httpx2.Timeout(TIMEOUT_S),
        event_hooks={"response": [hook]},
    )


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structuredContent", None) or getattr(
        result, "structured_content", None
    )
    text = next(
        (c.text for c in getattr(result, "content", None) or [] if getattr(c, "text", None)), ""
    )
    if getattr(result, "isError", False) or getattr(result, "is_error", False):
        raise ToolFailed(text[:300] or "RunSynergy refused the call")
    if isinstance(structured, dict):
        return structured
    try:
        value = json.loads(text) if text else {}
    except ValueError:
        return {"text": text}
    return value if isinstance(value, dict) else {"value": value}


async def _run(url: str, token: str, calls: Sequence[Call], statuses: list[int]) -> list[Any]:
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    out: list[Any] = []
    async with (
        async_client(token, statuses.append) as client,
        streamable_http_client(url, http_client=client) as (read, write),
        ClientSession(read, write, read_timeout_seconds=TIMEOUT_S) as session,
    ):
        await session.initialize()
        for name, args in calls:
            try:
                out.append(_payload(await session.call_tool(name, args)))
            except ToolFailed as exc:
                out.append(exc)
    return out


def _once(url: str, token: str, calls: Sequence[Call]) -> list[Any]:
    statuses: list[int] = []
    try:
        result = anyio.run(_run, url, token, calls, statuses)
    except Exception as exc:
        if 401 in statuses:
            raise Unauthorized() from None
        raise ConnectionError(f"RunSynergy's MCP could not be read: {type(exc).__name__}") from exc
    if 401 in statuses:
        raise Unauthorized()
    return result


def call(store, calls: Sequence[Call]) -> list[Any]:
    """Run the calls in one session. Each answer is a dict, or a :class:`ToolFailed` for a
    tool that refused. A refused token is refreshed once."""
    server = mcp_link.server_of(store)
    if not server:
        raise mcp_link.LinkError("not_linked", "RunSynergy's MCP is not linked")
    token = mcp_link.access_token(store)
    try:
        return _once(server["resource"], token, calls)
    except Unauthorized:
        token = mcp_link.access_token(store, rejected=token)
        try:
            return _once(server["resource"], token, calls)
        except Unauthorized:
            raise mcp_link.LinkError(
                "reauth", "Link RunSynergy again under Settings → Sources"
            ) from None
