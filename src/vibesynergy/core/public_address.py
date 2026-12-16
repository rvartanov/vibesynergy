"""The addresses this install publishes, and what to do when ``[server] public_url`` moves.

Every public URL (OAuth issuer and metadata, the MCP connector, share links, the calendar
feed, webhook and OAuth callbacks) derives from ``[server] public_url``; this module lists
them in one place, for ``vibesynergy check urls`` and for the one-time notice in the portal
after the address changed. Nothing here is stored but the last address seen, one small JSON
file in the data folder.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any
from urllib.parse import urlsplit

FILE = "public-address.json"
PREFIX = "/vibesynergy"


def _host(url: str | None) -> str:
    return (urlsplit(url).hostname or "").lower() if url else ""


def published_urls(settings: Any) -> list[tuple[str, str]]:
    """(label, url) for every address the install gives out, from the settings alone.
    Empty without a public address."""
    base = settings.public_url
    if not base:
        return []
    from vibesynergy.portal.hosts import canonical_url, share_base

    found = [
        ("MCP connector", f"{base}/mcp"),
        ("OAuth issuer", f"{base}{PREFIX}"),
        ("OAuth protected resource", f"{base}/.well-known/oauth-protected-resource/mcp"),
        ("OAuth authorization server", f"{base}{PREFIX}/.well-known/oauth-authorization-server"),
        ("OAuth authorize", f"{base}{PREFIX}/authorize"),
        ("OAuth token", f"{base}{PREFIX}/token"),
        ("Share links", f"{share_base(settings)}{PREFIX}/share/<code>/"),
        ("Calendar feed", f"{base}{PREFIX}/calendar/<token>.ics"),
        ("Strava callback", f"{base}{PREFIX}/strava/callback"),
        ("Strava webhook", f"{base}{PREFIX}/strava/webhook/<token>"),
        ("Withings callback", f"{base}{PREFIX}/withings/callback"),
        ("Withings webhook", f"{base}{PREFIX}/withings/notify/<token>"),
    ]
    own = canonical_url(settings)
    if own:
        found.append(("Portal and mail links", own))
    return found


def stale_callbacks(settings: Any, found: dict[str, list[str]]) -> list[str]:
    """Warnings for provider registrations (label -> callback URLs the provider holds) that
    point at another host than ``public_url``. Read-only: it only compares."""
    public = _host(settings.public_url)
    out = []
    for label, urls in found.items():
        for url in urls:
            host = _host(url)
            if host and host != public:
                out.append(
                    f"{label} still calls {host}; register it again for {public or 'public_url'} "
                    "(see INSTALL.md, Moving to a new public address)."
                )
    return out


def problems(settings: Any) -> list[str]:
    """Plain warnings when the published addresses disagree with ``public_url``."""
    base = settings.public_url
    if not base:
        return ["[server] public_url is empty: no connector, share link or webhook address."]
    from vibesynergy.portal.hosts import canonical_url, share_base

    out: list[str] = []
    public = _host(base)
    own = canonical_url(settings)
    if own and _host(own) != public:
        out.append(
            f"Links in mail and the portal use {own}, not {base}. "
            "Remove [server] canonical_url (or [portal] hosts) if they should move too."
        )
    shared = share_base(settings)
    if shared and _host(shared) != public:
        out.append(f"New share links start with {shared}, not {base}.")
    rp_id = str((settings.portal or {}).get("passkey_rp_id") or "").strip().lower().rstrip(".")
    if rp_id:
        for label, host in (("public address", public), ("portal address", _host(own))):
            if host and host != rp_id and not host.endswith("." + rp_id):
                out.append(
                    f"Passkeys ([portal] passkey_rp_id = {rp_id}) do not work on {label} {host}."
                )
    previous = changed(settings)
    if previous:
        out.append(
            f"The public address changed from {previous}: register the AI connector again, "
            "and update the callback address at Strava (and Withings)."
        )
    return out


def _path(settings: Any):
    return settings.data_dir / FILE


def _load(settings: Any) -> dict[str, Any]:
    try:
        stored = json.loads(_path(settings).read_text())
    except (OSError, ValueError):
        return {}
    return stored if isinstance(stored, dict) else {}


def _save(settings: Any, state: dict[str, Any]) -> None:
    target = _path(settings)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, suffix=".tmp") as tmp:
        json.dump(state, tmp, indent=2)
    os.replace(tmp.name, target)


def observe(settings: Any) -> None:
    """Remember the public address; when it differs from the one seen before, open the
    notice (kept until the athlete dismisses it). The first run only records it."""
    current = settings.public_url
    if not current:
        return
    state = _load(settings)
    seen = state.get("seen")
    if seen == current:
        return
    new = {"seen": current}
    if seen:
        new["changed_from"] = seen
    _save(settings, new)


def changed(settings: Any) -> str | None:
    """The previous public address while the notice is open, else None."""
    previous = _load(settings).get("changed_from")
    return str(previous) if previous else None


def notice(settings: Any) -> dict[str, Any] | None:
    """What Settings → Sources shows once after a move; None when there is nothing to do."""
    observe(settings)
    previous = changed(settings)
    if not previous or not settings.public_url:
        return None
    return {
        "from": previous,
        "mcp_url": f"{settings.public_url}/mcp",
        "to": settings.public_url,
    }


def dismiss(settings: Any) -> None:
    state = _load(settings)
    state.pop("changed_from", None)
    if settings.public_url:
        state["seen"] = settings.public_url
    _save(settings, state)
